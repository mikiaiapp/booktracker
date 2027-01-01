// Elementos <audio> únicos y persistentes (uno para las lecturas y otro para el podcast), fuera de cualquier pantalla:
// así el audio no se corta al cambiar de menú dentro de la app.
const hosts = {}

export function hostAudio(kind) {
  if (!hosts[kind]) {
    const a = document.createElement('audio')
    a.preload = 'metadata'
    a.style.display = 'none'
    document.body.appendChild(a)
    hosts[kind] = a
  }
  return hosts[kind]
}
