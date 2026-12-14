"""Cliente fino para a API do OpenRouter (texto e vídeo)."""
import logging
from urllib.parse import urljoin, urlparse

import requests
from django.conf import settings

log = logging.getLogger(__name__)


class OpenRouterError(Exception):
    def __init__(self, message, status=None, retryable=False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


class OpenRouterNotConfigured(OpenRouterError):
    pass


class OpenRouterClient:
    def __init__(self, api_key=None, base_url=None, session=None):
        self.api_key = api_key or settings.OPENROUTER_API_KEY
        if not self.api_key:
            raise OpenRouterNotConfigured("A chave OPENROUTER_API_KEY não está configurada no servidor.")
        self.base_url = (base_url or settings.OPENROUTER_BASE_URL).rstrip("/")
        self.session = session or requests.Session()

    # -- helpers -----------------------------------------------------------
    def _headers(self):
        return {
            "Authorization": f"Bearer {self.api_key}",
            "HTTP-Referer": settings.OPENROUTER_APP_URL,
            "X-OpenRouter-Title": settings.OPENROUTER_APP_TITLE,
        }

    def _is_trusted_url(self, url):
        """Só enviamos a chave para o host configurado ou subdomínios openrouter.ai."""
        base = urlparse(self.base_url)
        target = urlparse(url)
        if target.scheme not in ("https", base.scheme):
            return False
        host = target.hostname or ""
        return host == base.hostname or host == "openrouter.ai" or host.endswith(".openrouter.ai")

    @staticmethod
    def _error_from(response):
        message = ""
        try:
            body = response.json()
            err = body.get("error")
            message = err.get("message") if isinstance(err, dict) else (err or body.get("message", ""))
        except ValueError:
            message = response.text[:300]
        status = response.status_code
        if status == 401:
            message = "Chave do OpenRouter inválida ou sem permissões."
        elif status == 402:
            message = "Saldo insuficiente no OpenRouter."
        elif not message:
            message = f"Erro {status} do OpenRouter."
        retryable = status == 429 or status >= 500
        return OpenRouterError(message, status=status, retryable=retryable)

    def _request(self, method, url, timeout=(10, 90), **kwargs):
        headers = {**self._headers(), **kwargs.pop("headers", {})}
        try:
            response = self.session.request(method, url, headers=headers, timeout=timeout, **kwargs)
        except requests.RequestException as exc:
            raise OpenRouterError(f"Falha de rede ao contactar o OpenRouter: {exc}", retryable=True) from exc
        if response.status_code >= 400:
            raise self._error_from(response)
        return response

    def _json(self, response):
        try:
            return response.json()
        except ValueError as exc:
            raise OpenRouterError("Resposta inválida do OpenRouter.", retryable=True) from exc

    # -- catálogo ------------------------------------------------------------
    def list_text_models(self):
        resp = self._request("GET", f"{self.base_url}/models", params={"sort": "intelligence-high-to-low"})
        return self._json(resp).get("data", [])

    def list_video_models(self):
        resp = self._request("GET", f"{self.base_url}/videos/models")
        return self._json(resp).get("data", [])

    def video_popularity(self):
        """IDs de modelos de vídeo por uso semanal (melhor esforço; pode falhar)."""
        resp = self._request(
            "GET",
            f"{self.base_url}/models",
            params={"output_modalities": "video", "sort": "top-weekly"},
        )
        return [m.get("id") for m in self._json(resp).get("data", []) if m.get("id")]

    # -- texto ---------------------------------------------------------------
    def chat(self, model, messages, json_schema=None, temperature=0.7):
        """Devolve o texto da resposta. Com `json_schema=(nome, schema)` pede saída estruturada,
        e volta a tentar sem ela se o modelo a rejeitar."""
        body = {"model": model, "messages": messages, "temperature": temperature}
        if json_schema:
            name, schema = json_schema
            structured = {
                **body,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": name, "strict": True, "schema": schema},
                },
            }
            try:
                return self._chat_content(structured)
            except OpenRouterError as exc:
                if exc.status != 400:
                    raise
                log.info("Modelo %s rejeitou saída estruturada; a repetir sem ela.", model)
        return self._chat_content(body)

    def _chat_content(self, body):
        resp = self._request("POST", f"{self.base_url}/chat/completions", json=body, timeout=(10, 180))
        data = self._json(resp)
        if data.get("error"):
            err = data["error"]
            raise OpenRouterError(err.get("message", "Erro do modelo.") if isinstance(err, dict) else str(err))
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise OpenRouterError("O modelo devolveu uma resposta vazia.") from exc
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        if not content or not content.strip():
            raise OpenRouterError("O modelo devolveu uma resposta vazia.")
        return content

    # -- vídeo ---------------------------------------------------------------
    def submit_video(self, payload):
        resp = self._request("POST", f"{self.base_url}/videos", json=payload, timeout=(10, 120))
        job = self._json(resp)
        if not job.get("id"):
            raise OpenRouterError("O OpenRouter não devolveu o identificador do trabalho de vídeo.")
        return job

    def polling_url_for(self, job):
        return job.get("polling_url") or f"{self.base_url}/videos/{job['id']}"

    def get_job(self, polling_url):
        if not self._is_trusted_url(polling_url):
            raise OpenRouterError("URL de acompanhamento não confiável.")
        return self._json(self._request("GET", polling_url))

    def download(self, job, polling_url, dest_file):
        """Descarrega o vídeo concluído para `dest_file` (objeto de ficheiro binário)."""
        unsigned = job.get("unsigned_urls") or []
        signed = job.get("urls") or []
        if unsigned:
            url = urljoin(polling_url, unsigned[0])
            if not self._is_trusted_url(url):
                raise OpenRouterError("URL de download não confiável.")
            response = self._stream("GET", url, send_key=True)
        elif signed:
            response = self._stream("GET", urljoin(polling_url, signed[0]), send_key=False)
        else:
            response = self._stream("GET", polling_url.rstrip("/") + "/content", send_key=True)
        with response:
            ctype = response.headers.get("Content-Type", "")
            if not (ctype.startswith("video/") or ctype.startswith("application/octet-stream")):
                raise OpenRouterError(f"Tipo de conteúdo inesperado no download: {ctype or 'desconhecido'}.", retryable=True)
            size = 0
            for chunk in response.iter_content(chunk_size=1024 * 256):
                if chunk:
                    dest_file.write(chunk)
                    size += len(chunk)
        if size == 0:
            raise OpenRouterError("O vídeo descarregado está vazio.", retryable=True)
        return size

    def _stream(self, method, url, send_key):
        headers = self._headers() if send_key else {}
        try:
            response = self.session.request(method, url, headers=headers, timeout=(10, 300), stream=True)
        except requests.RequestException as exc:
            raise OpenRouterError(f"Falha de rede no download: {exc}", retryable=True) from exc
        if response.status_code >= 400:
            err = self._error_from(response)
            response.close()
            # 404 logo após "completed" = armazenamento ainda a finalizar.
            if response.status_code == 404:
                err.retryable = True
            raise err
        return response
