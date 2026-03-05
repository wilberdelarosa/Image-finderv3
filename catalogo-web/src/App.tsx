import { useEffect, useMemo, useState } from 'react'
import { supabase } from './supabaseClient'

type ExtractionStatus = {
  status: 'idle' | 'running' | 'success' | 'error'
  startedAt?: string
  finishedAt?: string
  message?: string
  lastOutput?: string
}

type DocumentModule = {
  id: string
  name: string
  fullPath: string
  segmentCode: string
  status: ExtractionStatus
}

type SegmentedProduct = {
  id: string
  segmento_codigo: string
  source_document: string
  categoria: string
  nombre: string
  descripcion: string
  imagen_url: string
}

function groupByCategory(products: SegmentedProduct[]) {
  const groups: Record<string, SegmentedProduct[]> = {}
  for (const product of products) {
    const key = product.categoria || 'otros'
    if (!groups[key]) groups[key] = []
    groups[key].push(product)
  }
  return Object.entries(groups).sort((a, b) => b[1].length - a[1].length)
}

function App() {
  const [modules, setModules] = useState<DocumentModule[]>([])
  const [products, setProducts] = useState<SegmentedProduct[]>([])
  const [activeModuleId, setActiveModuleId] = useState('')
  const [loading, setLoading] = useState(true)
  const [running, setRunning] = useState<string>('')
  const [message, setMessage] = useState('')

  useEffect(() => {
    void refreshAll()
  }, [])

  useEffect(() => {
    const timer = setInterval(() => {
      void fetchModules()
    }, 5000)
    return () => clearInterval(timer)
  }, [])

  async function fetchModules() {
    try {
      const response = await fetch('/api/documents')
      if (!response.ok) throw new Error('Local API failed')
      const payload = await response.json()
      const docs = (payload?.documents || []) as DocumentModule[]
      setModules(docs)
      setActiveModuleId((prev) => {
        if (!prev && docs.length > 0) return docs[0].id
        return prev
      })
    } catch (error) {
      // Fallback para Vercel: cargar segmentos desde Supabase
      const { data, error: err } = await supabase.from('catalogo_segmentos').select('*')
      if (!err && data) {
        const docs = data.map((seg) => ({
          id: seg.id || seg.codigo,
          name: seg.nombre || seg.codigo,
          fullPath: seg.descripcion || 'Vercel Deployment',
          segmentCode: seg.codigo,
          status: { status: 'success' },
        })) as DocumentModule[]
        setModules(docs)
        setActiveModuleId((prev) => {
          if (!prev && docs.length > 0) return docs[0].id
          return prev
        })
      }
    }
  }

  async function fetchProducts() {
    const { data, error } = await supabase
      .from('catalogo_productos_segmentados')
      .select('id, segmento_codigo, source_document, categoria, nombre, descripcion, imagen_url')
      .order('source_page', { ascending: true })

    if (error) {
      throw error
    }
    setProducts((data || []) as SegmentedProduct[])
  }

  async function refreshAll() {
    try {
      setLoading(true)
      await Promise.all([fetchModules(), fetchProducts()])
    } catch (error: any) {
      console.error(error)
      setMessage(error?.message || 'No se pudo cargar información')
    } finally {
      setLoading(false)
    }
  }

  async function startExtraction(module: DocumentModule) {
    try {
      setRunning(module.id)
      setMessage('')
      const response = await fetch('/api/extraction/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          pdfPath: module.fullPath,
          segmentCode: module.segmentCode,
          segmentName: module.name.replace(/\.pdf$/i, ''),
        }),
      })
      const payload = await response.json()
      if (!response.ok) {
        throw new Error(payload?.error || 'No se pudo iniciar la extracción')
      }
      setMessage(`Extracción iniciada para ${module.name}`)
      await fetchModules()
      await fetchProducts()
    } catch (error: any) {
      setMessage(error?.message || 'Error lanzando extracción')
    } finally {
      setRunning('')
    }
  }

  const [searchTerm, setSearchTerm] = useState('')

  const activeModule = useMemo(
    () => modules.find((item) => item.id === activeModuleId) || null,
    [modules, activeModuleId],
  )

  const activeProducts = useMemo(() => {
    if (!activeModule) return []
    let bySegment = products.filter((p) => p.segmento_codigo === activeModule.segmentCode)
    
    if (searchTerm.trim()) {
      const q = searchTerm.toLowerCase()
      bySegment = bySegment.filter(p => 
        (p.nombre && p.nombre.toLowerCase().includes(q)) ||
        (p.descripcion && p.descripcion.toLowerCase().includes(q)) ||
        (p.categoria && p.categoria.toLowerCase().includes(q))
      )
    }
    return bySegment
  }, [products, activeModule, searchTerm])

  const categories = useMemo(() => groupByCategory(activeProducts), [activeProducts])

  return (
    <div className="min-h-screen bg-[#050812] text-slate-100 p-6 md:p-8">
      <div className="max-w-7xl mx-auto space-y-6">
        <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
          <div className="flex flex-col gap-2">
            <h1 className="text-2xl md:text-3xl font-bold">Extracción por módulos de documento</h1>
            <p className="text-slate-400 text-sm">Cada documento PDF es un módulo. Dentro de cada módulo se muestran categorías y productos extraídos.</p>
            {message && <p className="text-indigo-300 text-sm">{message}</p>}
          </div>
          
          <div className="w-full md:w-72">
            <input 
              type="search" 
              placeholder="Buscar producto, modelo..." 
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="w-full bg-[#0a1022] border border-white/10 rounded-lg px-4 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500/50"
            />
          </div>
        </header>

        {loading ? (
          <div className="text-slate-400">Cargando módulos...</div>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-[320px_1fr] gap-6">
            <aside className="rounded-2xl border border-white/10 bg-[#0a1022] p-4 space-y-3 h-fit">
              <h2 className="text-sm uppercase tracking-wide text-slate-400">Documentos cargados</h2>
              {modules.length === 0 ? (
                <p className="text-sm text-slate-500">No hay PDFs en la carpeta `catalogo a buscar imagenes`.</p>
              ) : (
                modules.map((module) => {
                  const isActive = module.id === activeModuleId
                  const status = module.status?.status || 'idle'
                  return (
                    <div
                      key={module.id}
                      className={`rounded-xl border p-3 ${isActive ? 'border-indigo-500 bg-indigo-500/10' : 'border-white/10 bg-white/5'}`}
                    >
                      <button className="text-left w-full" onClick={() => setActiveModuleId(module.id)}>
                        <p className="font-medium text-sm break-words">{module.name}</p>
                        <p className="text-xs text-slate-400 mt-1">Segmento: {module.segmentCode}</p>
                        <p className="text-xs mt-1 text-slate-300">Estado: {status}</p>
                      </button>
                      <button
                        className="mt-3 w-full rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:bg-slate-600 px-3 py-2 text-sm font-medium"
                        onClick={() => startExtraction(module)}
                        disabled={running === module.id || status === 'running'}
                      >
                        {status === 'running' ? 'Extrayendo...' : 'Iniciar extracción de productos'}
                      </button>
                    </div>
                  )
                })
              )}
            </aside>

            <section className="rounded-2xl border border-white/10 bg-[#0a1022] p-4 md:p-5">
              {!activeModule ? (
                <p className="text-slate-400">Selecciona un documento para ver su módulo.</p>
              ) : (
                <>
                  <div className="mb-4">
                    <h3 className="text-xl font-semibold">Módulo: {activeModule.name}</h3>
                    <p className="text-sm text-slate-400">Archivo cargado: {activeModule.fullPath}</p>
                    <p className="text-sm text-slate-400 mt-1">Productos encontrados: {activeProducts.length}</p>
                  </div>

                  {categories.length === 0 ? (
                    <div className="rounded-xl border border-dashed border-white/20 p-8 text-center text-slate-400">
                      Este módulo todavía no tiene productos extraídos.
                    </div>
                  ) : (
                    <div className="space-y-6">
                      {categories.map(([category, items]) => (
                        <div key={category} className="space-y-3">
                          <h4 className="text-lg font-semibold capitalize">
                            {category} <span className="text-slate-400 text-sm">({items.length})</span>
                          </h4>
                          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4">
                            {items.map((product) => (
                              <article key={product.id} className="rounded-xl border border-white/10 bg-white/5 overflow-hidden">
                                <div className="h-40 bg-[#0d152d] flex items-center justify-center p-3">
                                  <img src={product.imagen_url} alt={product.nombre} className="max-w-full max-h-full object-contain" />
                                </div>
                                <div className="p-3 space-y-2">
                                  <p className="text-xs uppercase tracking-wide text-indigo-300">{category}</p>
                                  <h5 className="font-semibold text-sm line-clamp-2">{product.nombre}</h5>
                                  <p className="text-xs text-slate-400 line-clamp-3">{product.descripcion || 'Sin descripción'}</p>
                                </div>
                              </article>
                            ))}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </>
              )}
            </section>
          </div>
        )}
      </div>
    </div>
  )
}

export default App
