import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'node:path'
import fs from 'node:fs'
import { spawn } from 'node:child_process'

type ExtractionState = {
  status: 'idle' | 'running' | 'success' | 'error'
  startedAt?: string
  finishedAt?: string
  lastOutput?: string
  message?: string
}

const extractionState: Record<string, ExtractionState> = {}

function readJsonBody(req: any): Promise<any> {
  return new Promise((resolve, reject) => {
    let data = ''
    req.on('data', (chunk: Buffer) => {
      data += chunk.toString('utf8')
    })
    req.on('end', () => {
      try {
        resolve(data ? JSON.parse(data) : {})
      } catch (err) {
        reject(err)
      }
    })
    req.on('error', reject)
  })
}

function sendJson(res: any, statusCode: number, payload: any) {
  res.statusCode = statusCode
  res.setHeader('Content-Type', 'application/json; charset=utf-8')
  res.end(JSON.stringify(payload))
}

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    {
      name: 'local-extraction-api',
      configureServer(server) {
        server.middlewares.use('/api/documents', async (req, res) => {
          if (req.method !== 'GET') {
            sendJson(res, 405, { error: 'Method not allowed' })
            return
          }

          const docsDir = 'c:/Users/wilbe/Downloads/image finder/catalogo a buscar imagenes'
          if (!fs.existsSync(docsDir)) {
            sendJson(res, 200, { documents: [] })
            return
          }

          const files = fs.readdirSync(docsDir)
            .filter((name) => name.toLowerCase().endsWith('.pdf'))
            .sort((a, b) => a.localeCompare(b, 'es'))

          const documents = files.map((name) => {
            const fullPath = path.join(docsDir, name)
            const base = path.parse(name).name
            const segmentCode = base.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '') || 'documento'

            return {
              id: segmentCode,
              name,
              fullPath,
              segmentCode,
              status: extractionState[segmentCode] || { status: 'idle' },
            }
          })

          sendJson(res, 200, { documents })
        })

        server.middlewares.use('/api/extraction/status', async (req, res) => {
          if (req.method !== 'GET') {
            sendJson(res, 405, { error: 'Method not allowed' })
            return
          }
          sendJson(res, 200, { states: extractionState })
        })

        server.middlewares.use('/api/extraction/start', async (req, res) => {
          if (req.method !== 'POST') {
            sendJson(res, 405, { error: 'Method not allowed' })
            return
          }

          try {
            const body = await readJsonBody(req)
            const pdfPath = String(body?.pdfPath || '').trim()
            const segmentCode = String(body?.segmentCode || '').trim()
            const segmentName = String(body?.segmentName || '').trim()

            if (!pdfPath || !segmentCode) {
              sendJson(res, 400, { error: 'pdfPath y segmentCode son obligatorios' })
              return
            }

            if (!fs.existsSync(pdfPath)) {
              sendJson(res, 404, { error: `PDF no encontrado: ${pdfPath}` })
              return
            }

            const current = extractionState[segmentCode]
            if (current?.status === 'running') {
              sendJson(res, 409, { error: 'Ya hay una extracción en curso para este documento.' })
              return
            }

            extractionState[segmentCode] = {
              status: 'running',
              startedAt: new Date().toISOString(),
              message: 'Extracción iniciada',
              lastOutput: '',
            }

            const scriptPath = 'c:/Users/wilbe/Downloads/image finder/pdf_to_supabase/run_extraction.py'
            const pythonExe = 'c:/Users/wilbe/Downloads/image finder/pdf_to_supabase/venv/Scripts/python.exe'

            const args = [
              `"${scriptPath}"`,
              '--pdf', `"${pdfPath}"`,
              '--segmento', segmentCode,
              '--segmento-nombre', `"${segmentName || segmentCode}"`,
            ]

            const child = spawn(`"${pythonExe}"`, args, {
              cwd: 'c:/Users/wilbe/Downloads/image finder',
              stdio: ['ignore', 'pipe', 'pipe'],
              shell: true,
              env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1' },
            })

            let outputBuffer = ''

            const appendOutput = (chunk: any) => {
              outputBuffer += chunk.toString('utf8')
              if (outputBuffer.length > 15000) {
                outputBuffer = outputBuffer.slice(-15000)
              }
              extractionState[segmentCode] = {
                ...extractionState[segmentCode],
                lastOutput: outputBuffer,
              }
            }

            child.stdout.on('data', appendOutput)
            child.stderr.on('data', appendOutput)

            child.on('close', (code) => {
              extractionState[segmentCode] = {
                ...extractionState[segmentCode],
                status: code === 0 ? 'success' : 'error',
                finishedAt: new Date().toISOString(),
                message: code === 0 ? 'Extracción completada' : `Extracción falló (exit=${code})`,
                lastOutput: outputBuffer,
              }
            })

            child.on('error', (error) => {
              extractionState[segmentCode] = {
                ...extractionState[segmentCode],
                status: 'error',
                finishedAt: new Date().toISOString(),
                message: `No se pudo iniciar extracción: ${error.message}`,
                lastOutput: outputBuffer,
              }
            })

            sendJson(res, 202, { ok: true, message: 'Extracción lanzada', segmentCode })
          } catch (error: any) {
            sendJson(res, 500, { error: error?.message || 'Error interno' })
          }
        })
      },
    },
  ],
})
