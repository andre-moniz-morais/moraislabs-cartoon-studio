export function fmtContext(n) {
  if (!n) return ''
  return n >= 1_000_000 ? `${(n / 1_000_000).toFixed(n % 1_000_000 ? 1 : 0)}M ctx` : `${Math.round(n / 1000)}k ctx`
}

export function fmtPrice(n) {
  if (n === null || n === undefined) return ''
  if (n === 0) return 'grátis'
  return n < 0.01 ? `$${n.toFixed(4)}` : `$${Number(n.toFixed(2))}`
}

export function fmtDate(iso) {
  return new Date(iso).toLocaleString('pt-PT', { dateStyle: 'short', timeStyle: 'short' })
}

export const STATUS_LABEL = {
  draft: 'Rascunho',
  planning: 'A planear cenas…',
  planned: 'Cenas prontas',
  generating: 'A gerar vídeos…',
  done: 'Concluído',
  idle: 'Por gerar',
  queued: 'Em fila',
  completed: 'Pronta',
  failed: 'Falhou',
}
