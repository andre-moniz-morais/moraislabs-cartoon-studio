import { reactive } from 'vue'

const KEY = 'cs_token'

function readToken() {
  try {
    return localStorage.getItem(KEY) || ''
  } catch {
    return ''
  }
}

export const session = reactive({ token: readToken(), user: null })

export function setToken(token) {
  session.token = token
  try {
    if (token) localStorage.setItem(KEY, token)
    else localStorage.removeItem(KEY)
  } catch {
    /* armazenamento indisponível */
  }
}

let onUnauthorized = () => {}
export function setUnauthorizedHandler(fn) {
  onUnauthorized = fn
}

export class ApiError extends Error {
  constructor(message, status, data) {
    super(message)
    this.status = status
    this.data = data
  }
}

function messageFrom(data) {
  if (!data) return ''
  if (typeof data === 'string') return data
  if (data.detail) return Array.isArray(data.detail) ? data.detail.join(' ') : String(data.detail)
  const first = Object.values(data)[0]
  if (Array.isArray(first)) return first.join(' ')
  return typeof first === 'string' ? first : ''
}

async function request(method, path, body) {
  const headers = {}
  if (session.token) headers.Authorization = `Token ${session.token}`
  let payload
  if (body instanceof FormData) {
    payload = body
  } else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  let res
  try {
    res = await fetch('/api' + path, { method, headers, body: payload })
  } catch {
    throw new ApiError('Sem ligação ao servidor.', 0)
  }
  if (res.status === 204) return null
  let data = null
  try {
    data = await res.json()
  } catch {
    /* corpo vazio ou não-JSON */
  }
  if (!res.ok) {
    if (res.status === 401 && session.token) {
      setToken('')
      onUnauthorized()
    }
    throw new ApiError(messageFrom(data) || `Erro ${res.status}`, res.status, data)
  }
  return data
}

export const api = {
  get: (path) => request('GET', path),
  post: (path, body) => request('POST', path, body ?? {}),
  patch: (path, body) => request('PATCH', path, body),
  del: (path) => request('DELETE', path),
  upload: (path, formData) => request('POST', path, formData),
}
