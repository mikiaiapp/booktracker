import React, { useEffect, useState } from 'react'
import toast from 'react-hot-toast'
import { Copy, RefreshCw } from 'lucide-react'
import { api } from '../utils/api'

const buildPrompt = (token) => `Crea un atajo de iPhone llamado «Subir a BookTracker» con estas acciones, en este orden:

Configuración del atajo: que aparezca en la hoja de Compartir («Mostrar en la hoja para compartir») y que acepte como entrada solo Archivos y PDF.

1. «Obtener nombre» de la Entrada del atajo. Guárdalo en una variable «Nombre».
2. «Codificar» la Entrada del atajo con «Base64», con los saltos de línea en «Ninguno». Guárdalo en una variable «Archivo».
3. «Obtener contenido de URL»:
   - URL: ${window.location.origin}/api/books/shortcut-upload
   - Método: POST
   - Cabeceras: «Authorization» = Bearer ${token} y «Content-Type» = application/json
   - Cuerpo de la solicitud: JSON con dos campos de tipo texto: «filename» = la variable «Nombre» y «base64Data» = la variable «Archivo».
4. «Obtener diccionario de» el contenido de la URL.
5. «Obtener valor del diccionario» con la clave «id» y guárdalo en una variable «Id».
6. «Si» «Id» tiene algún valor: «Abrir URL» ${window.location.origin}/book/ seguido de «Id», para ver la ficha del libro. «Si no»: «Obtener valor del diccionario» (del paso 4) con la clave «detail» y «Mostrar notificación» con el título «BookTracker» y ese valor como cuerpo. Termina el «Si».

No pidas más confirmaciones y no añadas más acciones.`

export default function ShortcutCard() {
  const [token, setToken] = useState('')

  useEffect(() => {
    api.get('/users/shortcut-token')
      .then(({ data }) => setToken(data.token))
      .catch(() => toast.error('No se pudo obtener la clave del atajo'))
  }, [])

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(buildPrompt(token))
      toast.success('Prompt copiado')
    } catch {
      toast.error('No se pudo copiar: selecciona el texto y cópialo a mano')
    }
  }

  const handleReset = async () => {
    if (!window.confirm('El atajo que ya tengas dejará de funcionar. ¿Generar una clave nueva?')) return
    try {
      const { data } = await api.post('/users/shortcut-token')
      setToken(data.token)
      toast.success('Clave nueva: vuelve a crear el atajo')
    } catch {
      toast.error('No se pudo generar la clave')
    }
  }

  if (!token) return <p style={{ color: 'var(--mist)', fontSize: '0.9rem' }}>Cargando...</p>

  return (
    <div style={{ display: 'grid', gap: '1rem' }}>
      <p style={{ color: 'var(--mist)', fontSize: '0.9rem', margin: 0 }}>
        Para dar de alta un libro compartiendo un PDF o EPUB: en la app <strong>Atajos</strong>, crea un atajo con IA y pega este prompt.
        Lleva tu clave personal, no lo compartas.
      </p>
      <pre style={{ margin: 0, padding: '1rem', whiteSpace: 'pre-wrap', wordBreak: 'break-word', userSelect: 'all', fontSize: '0.75rem', border: '1px solid var(--paper-dark)', borderRadius: 8, maxHeight: '11rem', overflowY: 'auto' }}>
        {buildPrompt(token)}
      </pre>
      <button className="premium-btn primary" style={{ justifyContent: 'center' }} onClick={handleCopy}>
        <Copy size={16} /> Copiar prompt
      </button>
      <button className="premium-btn secondary" style={{ justifyContent: 'center' }} onClick={handleReset}>
        <RefreshCw size={16} /> Generar clave nueva
      </button>
    </div>
  )
}
