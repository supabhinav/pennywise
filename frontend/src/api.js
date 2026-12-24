let onSignedOut = () => {}
export const whenSignedOut = (callback) => { onSignedOut = callback }

async function check(response) {
  if (response.ok) return response
  const data = await response.json().catch(() => ({}))
  if (response.status === 423 || (response.status === 401 && !response.url.endsWith('/login'))) onSignedOut()
  throw new Error(data.error || 'Something went wrong. Please try again.')
}

async function send(method, path, body) {
  const options = method === 'GET' ? {} : { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body ?? {}) }
  let response
  try {
    response = await fetch('/api/' + path, options)
  } catch {
    throw new Error('PennyWise is not running. Start it again, then reload this page.')
  }
  return check(response)
}

export const query = (values) =>
  '?' + new URLSearchParams(Object.entries(values).filter(([, v]) => v !== '' && v != null)).toString()

export const get = async (path) => (await send('GET', path)).json()
export const post = async (path, body) => (await send('POST', path, body)).json()
export const put = async (path, body) => (await send('PUT', path, body)).json()
export const del = async (path) => (await send('DELETE', path)).json()

export async function download(path) {
  const response = await send('GET', path)
  const name = response.headers.get('content-disposition')?.match(/filename="(.+)"/)?.[1] || 'pennywise'
  const url = URL.createObjectURL(await response.blob())
  Object.assign(document.createElement('a'), { href: url, download: name }).click()
  setTimeout(() => URL.revokeObjectURL(url), 10000)
}

/** Send a chat message and call onEvent for every line of the reply. */
export async function chat(message, onEvent) {
  const reader = (await send('POST', 'chat', { message })).body.pipeThrough(new TextDecoderStream()).getReader()
  let rest = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) return
    const lines = (rest + value).split('\n')
    rest = lines.pop()
    lines.filter(Boolean).forEach((line) => onEvent(JSON.parse(line)))
  }
}
