# Cartoon Studio

Plataforma pequena, com login, para criar vídeos de desenhos animados com **personagens fixas**.

Fluxo:

1. O utilizador descreve o vídeo passo a passo e escolhe o elenco (personagens fixas).
2. Escolhe **dois modelos do OpenRouter**, cada um ordenado do melhor para o pior:
   - modelo de **texto**, que divide a história em clipes;
   - modelo de **vídeo**, que gera cada clipe.
3. O modelo de texto devolve a sequência de cenas. **O utilizador edita os prompts** (e duração, personagens, ordem) antes de gastar saldo.
4. Cada cena é gerada pelo modelo de vídeo, em paralelo.
5. Quando todos os clipes terminam, o sistema **compila-os automaticamente num único MP4** (ffmpeg), que se pode ver e descarregar.

## Como as personagens mantêm a mesma identidade

Cada personagem tem uma descrição fixa e até 4 imagens de referência. Em **todas** as cenas em que aparece:

- a descrição é injetada no prompt final (estilo + personagens + cena);
- as imagens seguem em `input_references` (em rodízio entre personagens, até `MAX_REFERENCE_IMAGES`).

O modelo de texto só usa os **nomes** das personagens; nunca reescreve o aspeto delas. O ecrã mostra o «prompt final» de cada cena.
Se o modelo de vídeo não aceitar imagens, a cena avisa que a identidade depende só da descrição.
Nenhum modelo garante identidade perfeita: usa imagens de referência limpas e no mesmo estilo.

## Arrancar (Docker)

```bash
cp .env.example .env     # preenche OPENROUTER_API_KEY, DJANGO_SECRET_KEY, POSTGRES_PASSWORD
docker compose up --build
```

Abre http://localhost:8080 e cria conta. Para criar um administrador (também permite personagens globais, partilhadas por todos):

```bash
docker compose exec backend python manage.py createsuperuser
```

Serviços: `db` (Postgres), `redis`, `backend` (Django/DRF + gunicorn), `worker` (Celery + ffmpeg), `web` (nginx com o Vue compilado).

## Desenvolvimento local

```bash
# backend (SQLite, tarefas Celery executadas na hora)
cd backend && python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
export DJANGO_DEBUG=1 CELERY_EAGER=1 OPENROUTER_API_KEY=sk-or-...
python manage.py migrate && python manage.py runserver

# frontend (proxy para :8000)
cd frontend && npm install && npm run dev      # http://localhost:5173

# testes (precisam de ffmpeg para o teste da compilação)
cd backend && DJANGO_DEBUG=1 CELERY_EAGER=1 python manage.py test studio
```

## Ordenação dos modelos (melhor → pior)

- **Texto**: `GET /models?sort=intelligence-high-to-low` (índice de inteligência da Artificial Analysis, fornecido pelo OpenRouter). Modelos sem avaliação ficam no fim.
- **Vídeo**: o OpenRouter **não publica ranking de qualidade para vídeo**. A ordem é: lista curada → resolução máxima e preço (proxy de qualidade) → popularidade semanal. Para fixar a tua própria ordem, define `VIDEO_MODEL_PRIORITY=google/veo-3.1,alibaba/wan-3.0` no `.env`; o que lá puseres passa à frente.

Os catálogos ficam em cache 1 hora (`MODEL_CACHE_SECONDS`).

## Notas

- **Ainda não foi testado contra o OpenRouter real**: a API foi implementada a partir da documentação (`POST /api/v1/videos`, polling, `/videos/models`) e testada com um OpenRouter simulado (testes automáticos e um teste completo no browser). Faz uma primeira geração curta para confirmar, sobretudo o suporte a `input_references` no modelo escolhido.
- A chave do OpenRouter é do servidor e todos os utilizadores gastam o mesmo saldo. `ALLOW_REGISTRATION=0` fecha o registo.
- Antes de gerar, o utilizador confirma quantos clipes vão ser pagos. O custo real de cada clipe (`usage.cost`) fica guardado e o total aparece no projeto.
- Os ficheiros em `/media/` têm nomes aleatórios mas são servidos sem autenticação (quem tiver o link vê o vídeo). Se precisares de privacidade estrita, põe-nos atrás de URLs assinados.
- Os vídeos do OpenRouter expiram: o sistema copia cada clipe para o disco assim que fica pronto.
- Cenas que falham podem ser repetidas individualmente; ao regenerar uma cena, o MP4 final é recompilado quando todas estiverem prontas.

## Estrutura

```
backend/studio/services/   openrouter.py (cliente) · ranking.py · catalog.py · prompts.py · video.py · stitching.py
backend/studio/tasks.py    plan_project · generate_scene · poll_scene · stitch_project
frontend/src/views/        Login · Projects · Characters · ProjectEditor (3 passos)
```
