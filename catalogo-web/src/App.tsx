import { useState, useEffect, useMemo } from 'react'
import { supabase } from './supabaseClient'
import { motion, AnimatePresence } from 'framer-motion'
import { 
  Search, Menu, X, Filter, 
  Wind, ThermometerSnowflake, Coffee, Zap, Info, ChevronRight 
} from 'lucide-react'

// Icon mapping based on strings for categories
const iconMap: Record<string, React.ReactNode> = {
  'Todos': <Zap size={18} />,
  'Climatización': <Wind size={18} />,
  'Refrigeración': <ThermometerSnowflake size={18} />,
  'Cocina': <Coffee size={18} />,
}

// Function to auto-categorize based on title
const autoCategorize = (title: string): string => {
  const t = title.toLowerCase()
  if (t.includes('abanico') || t.includes('ventilador')) return 'Climatización'
  if (t.includes('nevera') || t.includes('congelador') || t.includes('enfriador')) return 'Refrigeración'
  if (t.includes('licuadora') || t.includes('batidora') || t.includes('cafetera') || t.includes('freidora') || t.includes('horno') || t.includes('tostadora') || t.includes('arrocera') || t.includes('pizzera') || t.includes('plancha')) return 'Cocina'
  return 'Otros'
}

interface Product {
  id: string
  nombre: string
  descripcion: string
  imagen_url: string
  categoria?: string
}

function App() {
  const [products, setProducts] = useState<Product[]>([])
  const [loading, setLoading] = useState(true)
  const [searchQuery, setSearchQuery] = useState('')
  const [activeCategory, setActiveCategory] = useState('Todos')
  const [isSidebarOpen, setIsSidebarOpen] = useState(true)
  const [selectedProduct, setSelectedProduct] = useState<Product | null>(null)

  useEffect(() => {
    fetchProducts()
  }, [])

  async function fetchProducts() {
    try {
      setLoading(true)
      const { data, error } = await supabase
        .from('productos')
        .select('*')
        .order('nombre', { ascending: true })
      
      if (error) throw error
      
      // Auto-categorize
      const mapped = (data || []).map(p => ({
        ...p,
        categoria: autoCategorize(p.nombre)
      }))

      setProducts(mapped)
    } catch (error) {
      console.error('Error fetching products:', error)
    } finally {
      setLoading(false)
    }
  }

  const filteredProducts = useMemo(() => {
    return products.filter(p => {
      const matchesSearch = p.nombre.toLowerCase().includes(searchQuery.toLowerCase()) || 
                            (p.descripcion && p.descripcion.toLowerCase().includes(searchQuery.toLowerCase()))
      const matchesCategory = activeCategory === 'Todos' || p.categoria === activeCategory
      return matchesSearch && matchesCategory
    })
  }, [products, searchQuery, activeCategory])

  const categories = ['Todos', 'Climatización', 'Refrigeración', 'Cocina', 'Otros']

  return (
    <div className="flex h-screen overflow-hidden bg-[#050812] text-slate-200">
      
      {/* Sidebar background overlay for mobile */}
      {!isSidebarOpen && (
        <div 
          className="fixed md:hidden inset-0 z-40 bg-black/60 backdrop-blur-sm"
          onClick={() => setIsSidebarOpen(true)}
        />
      )}

      {/* Sidebar */}
      <motion.aside
        initial={{ x: 0 }}
        animate={{ x: isSidebarOpen ? 0 : -300 }}
        transition={{ type: 'spring', damping: 25, stiffness: 200 }}
        className="fixed md:static inset-y-0 left-0 z-50 w-64 flex flex-col h-full bg-[#0a0f1d] border-r border-white/5 shadow-2xl shadow-black/50"
      >
        <div className="p-6 flex items-center justify-between border-b border-white/5">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-indigo-500 to-purple-600 flex items-center justify-center font-bold text-white shadow-lg shadow-indigo-500/30">
              P
            </div>
            <h1 className="text-xl font-bold bg-clip-text text-transparent bg-gradient-to-r from-white to-slate-400 tracking-tight">
              Premier
            </h1>
          </div>
          <button 
            className="md:hidden text-slate-400 hover:text-white"
            onClick={() => setIsSidebarOpen(false)}
          >
            <X size={20} />
          </button>
        </div>

        <div className="p-4 flex-1 overflow-y-auto">
          <div className="text-xs font-semibold text-slate-500 uppercase tracking-wider mb-4 px-2">
            Categorías
          </div>
          <nav className="space-y-1">
            {categories.map((cat) => (
              <button
                key={cat}
                onClick={() => setActiveCategory(cat)}
                className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-xl transition-all duration-200 ${
                  activeCategory === cat 
                  ? 'bg-indigo-500/10 text-indigo-400 shadow-sm shadow-indigo-500/5 font-medium' 
                  : 'text-slate-400 hover:text-slate-200 hover:bg-white/5'
                }`}
              >
                {iconMap[cat] || <Filter size={18} />}
                {cat}
                {activeCategory === cat && (
                  <motion.div layoutId="active-dot" className="ml-auto w-1.5 h-1.5 rounded-full bg-indigo-500 shadow-[0_0_8px_rgba(99,102,241,0.8)]" />
                )}
              </button>
            ))}
          </nav>
        </div>
      </motion.aside>

      {/* Main Content */}
      <main className="flex-1 flex flex-col h-full overflow-hidden relative">
        {/* Abstract Background Elements */}
        <div className="absolute top-[-10%] left-[-10%] w-[50%] h-[50%] rounded-full bg-indigo-900/20 blur-[120px] pointer-events-none" />
        <div className="absolute bottom-[-10%] right-[-10%] w-[40%] h-[40%] rounded-full bg-purple-900/10 blur-[100px] pointer-events-none" />

        {/* Top Header */}
        <header className="h-20 px-6 flex items-center justify-between z-10 border-b border-white/5 backdrop-blur-md bg-black/10">
          <div className="flex items-center gap-4 flex-1">
            {!isSidebarOpen && (
              <button 
                onClick={() => setIsSidebarOpen(true)}
                className="p-2 rounded-lg bg-white/5 text-slate-300 hover:bg-white/10 transition-colors"
              >
                <Menu size={20} />
              </button>
            )}
            
            <div className="relative max-w-md w-full glass rounded-2xl group transition-all duration-300 focus-within:ring-2 focus-within:ring-indigo-500/50">
              <Search className="absolute left-4 top-1/2 -translate-y-1/2 text-slate-400 group-focus-within:text-indigo-400 transition-colors" size={20} />
              <input 
                type="text"
                placeholder="Buscar productos, modelos..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="w-full bg-transparent border-none text-slate-100 placeholder:text-slate-500 pl-12 pr-4 py-3 focus:outline-none rounded-2xl"
              />
              {/* Fake keyboard shortcut hint */}
              <div className="absolute right-3 top-1/2 -translate-y-1/2 text-xs text-slate-500 font-mono hidden sm:flex items-center gap-1">
                <kbd className="px-1.5 py-0.5 rounded bg-white/5 border border-white/10">⌘</kbd>
                <kbd className="px-1.5 py-0.5 rounded bg-white/5 border border-white/10">K</kbd>
              </div>
            </div>
          </div>
        </header>

        {/* Scrollable Content */}
        <div className="flex-1 overflow-y-auto p-6 md:p-8 z-10 scroll-smooth">
          <div className="max-w-7xl mx-auto">
            
            <div className="flex items-center justify-between mb-8">
              <div>
                <h2 className="text-3xl font-bold text-white mb-2">{activeCategory}</h2>
                <p className="text-slate-400 text-sm">Mostrando {filteredProducts.length} resultados del catálogo</p>
              </div>
            </div>

            {loading ? (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-6">
                {[1, 2, 3, 4, 5, 6, 7, 8].map((i) => (
                  <div key={i} className="glass-card rounded-2xl h-80 animate-pulse bg-white/5" />
                ))}
              </div>
            ) : filteredProducts.length === 0 ? (
              <div className="flex flex-col items-center justify-center h-64 text-slate-500">
                <Search size={48} className="mb-4 opacity-20" />
                <p>No se encontraron productos para tu búsqueda.</p>
              </div>
            ) : (
              <motion.div 
                className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-6"
                initial="hidden"
                animate="visible"
                variants={{
                  visible: { transition: { staggerChildren: 0.05 } },
                }}
              >
                <AnimatePresence>
                  {filteredProducts.map((product) => (
                    <motion.div
                      onClick={() => setSelectedProduct(product)}
                      layout
                      initial={{ opacity: 0, scale: 0.9, y: 20 }}
                      animate={{ opacity: 1, scale: 1, y: 0 }}
                      exit={{ opacity: 0, scale: 0.9, transition: { duration: 0.2 } }}
                      key={product.id}
                      className="group glass-card rounded-3xl overflow-hidden flex flex-col relative transition-all duration-500 hover:-translate-y-2 hover:shadow-2xl hover:shadow-indigo-500/20 isolate cursor-pointer"
                    >
                      {/* Imagen con padding interno tipo pedestal */}
                      <div className="w-full h-56 bg-white/5 p-6 relative flex items-center justify-center">
                        <img 
                          src={product.imagen_url} 
                          alt={product.nombre}
                          className="max-h-full max-w-full object-contain filter drop-shadow-2xl transition-transform duration-500 group-hover:scale-110"
                        />
                        {/* Overlay Gradiente Hover */}
                        <div className="absolute inset-0 bg-gradient-to-t from-[#0f172a] via-transparent to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-300" />
                      </div>
                      
                      {/* Details Text */}
                      <div className="p-5 flex-1 flex flex-col justify-end bg-gradient-to-b from-transparent to-slate-900/90 relative z-10">
                        <div className="text-xs font-medium text-indigo-400 mb-2 uppercase tracking-wide">
                          {product.categoria || 'Catálogo'}
                        </div>
                        <h3 className="font-semibold text-lg text-slate-100 leading-tight mb-2 line-clamp-2 shadow-sm">
                          {product.nombre}
                        </h3>
                        {product.descripcion && (
                          <p className="text-sm text-slate-400 line-clamp-2 mt-auto">
                            {product.descripcion}
                          </p>
                        )}
                        
                        {/* Hover Actions */}
                        <div className="absolute left-0 right-0 bottom-0 p-5 translate-y-full group-hover:translate-y-0 opacity-0 group-hover:opacity-100 transition-all duration-300 bg-slate-900/95 backdrop-blur-md flex gap-2">
                           <button 
                             onClick={(e) => { e.stopPropagation(); setSelectedProduct(product); }}
                             className="flex-1 bg-indigo-500 hover:bg-indigo-600 text-white p-2 rounded-xl text-sm font-medium transition-colors flex items-center justify-center gap-1 shadow-lg shadow-indigo-500/30"
                           >
                             Detalles
                           </button>
                           <button 
                             onClick={(e) => { e.stopPropagation(); setSelectedProduct(product); }}
                             className="w-10 h-10 flex items-center justify-center bg-white/10 hover:bg-white/20 rounded-xl text-white transition-colors border border-white/5"
                           >
                             <ChevronRight size={18} />
                           </button>
                        </div>
                      </div>
                    </motion.div>
                  ))}
                </AnimatePresence>
              </motion.div>
            )}
          </div>
        </div>
      </main>

      {/* Product Details Modal Overlay */}
      <AnimatePresence>
        {selectedProduct && (
          <>
            <motion.div 
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => setSelectedProduct(null)}
              className="fixed inset-0 z-[60] bg-black/70 backdrop-blur-md"
            />
            <motion.div 
              initial={{ opacity: 0, scale: 0.95, y: 20 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.95, y: 20 }}
              className="fixed inset-0 z-[70] flex items-center justify-center p-4 py-10 pointer-events-none"
            >
              <div 
                className="bg-[#0b1021] border border-white/10 w-full max-w-4xl max-h-[90vh] rounded-3xl overflow-hidden shadow-2xl flex flex-col md:flex-row pointer-events-auto shadow-indigo-500/20"
                onClick={(e) => e.stopPropagation()}
              >
                {/* Left Side: Image */}
                <div className="md:w-1/2 bg-white/5 relative flex items-center justify-center p-10 min-h-[300px]">
                  <img 
                    src={selectedProduct.imagen_url} 
                    alt={selectedProduct.nombre} 
                    className="max-h-full max-w-full drop-shadow-2xl object-contain transition-transform hover:scale-105 duration-700" 
                  />
                  {/* Glowing backdrop circle */}
                  <div className="absolute w-[80%] h-[80%] rounded-full bg-white/5 blur-3xl -z-10" />
                </div>
                
                {/* Right Side: Details */}
                <div className="md:w-1/2 p-8 md:p-12 flex flex-col overflow-y-auto relative">
                  <button 
                    onClick={() => setSelectedProduct(null)}
                    className="absolute top-6 right-6 p-2 rounded-full bg-white/5 text-slate-400 hover:text-white hover:bg-white/10 transition-colors"
                  >
                    <X size={20} />
                  </button>

                  <div className="text-sm font-bold tracking-widest text-indigo-400 uppercase mb-4 flex items-center gap-2">
                    {iconMap[selectedProduct.categoria || 'Otros']}
                    {selectedProduct.categoria || 'Catálogo Premier'}
                  </div>

                  <h2 className="text-3xl md:text-4xl font-bold text-white mb-6 leading-tight">
                    {selectedProduct.nombre}
                  </h2>

                  <div className="flex-1">
                    <h3 className="text-sm font-semibold text-slate-400 uppercase tracking-wider mb-3">Descripción y Específicaciones</h3>
                    <p className="text-slate-300 text-base leading-relaxed p-5 bg-white/5 rounded-2xl border border-white/5 shadow-inner">
                      {selectedProduct.descripcion || 'No hay descripción detallada para este producto. Contacte a ventas para obtener más información técnica.'}
                    </p>
                  </div>

                  <div className="mt-8 pt-8 border-t border-white/10 flex flex-col gap-4">
                    <button className="w-full py-4 rounded-xl bg-gradient-to-r from-indigo-500 to-purple-600 hover:from-indigo-400 hover:to-purple-500 text-white font-semibold text-lg shadow-lg shadow-indigo-500/25 transition-all outline-none">
                      Añadir a Cotización
                    </button>
                    <button className="w-full py-4 rounded-xl bg-white/5 hover:bg-white/10 text-slate-300 font-medium transition-all outline-none flex items-center justify-center gap-2">
                      <Info size={18} /> Solicitar Ficha Técnica
                    </button>
                  </div>
                </div>
              </div>
            </motion.div>
          </>
        )}
      </AnimatePresence>
    </div>
  )
}

export default App
