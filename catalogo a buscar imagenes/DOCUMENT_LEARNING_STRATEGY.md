# Aprendizaje: Estrategias de Ingesta por Documento
**Estado: Activo - Reglas del Sistema Image Finder Pro**

Esta directriz le enseña a la IA (Agente) cómo interactuar automáticamente con cada PDF en la carpeta "catalogo a buscar imagenes" sin asistencia humana o modificaciones adicionales en el código fuente principal. 

## 1. Región Global: Segmentación Restricta
Todos los productos, sin excepción, extraídos de un documento `X.pdf` deben registrarse en la tabla de SQLite `products` usando:
```sql
INSERT INTO products(title, sku, brand, query, document_name, status)
VALUES(..., ..., ..., ..., 'X', 'new');
```
*Garantizando que la subida posterior a Google Drive quede anidada en `/lotes/YYYY-MM-DD/X/productos.json`.*

## 2. Ingesta Adaptativa por Documento (Criterios de Búsqueda)

### Caso A: El Criterio "LCE" (Links de Compra Externos / URLS.txt)
Si la fuente o las directrices apuntan fuertemente a compras locales (Ej: `Plaza Lama`).
1. **Regla de Query:** Forzar primero una búsqueda utilizando el operador `site:` en DuckDuckGo o Google. Ej: `Televisor TCL 55 pulgadas site:plazalama.com.do`.
2. **Priorización de Fuentes:** Rechazar temporalmente Amazon u otras genéricas; buscar la *foto de dónde se va a comprar* para extraerla nativamente primero, tal cual ordenó Wilber (“si hay en lce mejor”).

### Caso B: Catálogos puramente visuales (Ej: 'C. Sillas de Comedor', 'JENSEN', 'Salas FERIA')
Documentos pdf que tienen una imagen tras otra, acompañados de muy poco texto.
1. **Paso de IA:** Utilizar una herramienta de volcado de PDF a Imágenes nativa.
2. **Reconocimiento (Vision):** Enviar las imágenes purificadas al Vision Model. Pedir que el modelo deduzca qué es y construya un `title`, `brand`, `sku`.
3. **Puntuación Local:** La imagen extraída del propio PDF cuenta como la principal, y se buscan fotos del ambiente o contexto sumables para e-Commerce para nutrir las opciones. (“si hay foto hay de donde comprar”).

### Caso C: Documentos de Especificaciones Técnicas (Ej: 'CATALOGO ACT', 'drija')
Si el documento tiene tablas, hojas de producto, hojas excel transformadas a PDF sin casi fotos visibles o fotos pequeñas con marcas de agua.
1. **Paso de IA:** Extraer todo el Parsing Text con técnicas de Tablas/OCR. 
2. **Apropiación:** La IA unirá las celdas (Modelo + SKU + Marca) en una sola métrica de `Nombre`.
3. **Búsqueda Extendida:** Al carecer de fotos iniciales ricas, el sistema lanzará un `mode: "hybrid"` profundo enviando el `query` y `document_name` para encontrar en cualquier proveedor global la foto idónea del producto que describen las especificaciones ("si solo estan las especificaciones, tambine").

## 3. Cola de Pendientes (Reconocimiento del Crawler)
Cualquier archivo `.pdf` que entre a este directorio debe pasar primero por un OCR básico del propio agente, clasificado en A, B o C por la GPT, y luego ser inyectado como un array de diccionarios dentro de `importCatalogToDB` emulando el comportamiento del CSV general, atando para la eternidad el nombre del fichero PDF con el motor de Google Drive.
