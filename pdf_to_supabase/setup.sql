-- Ejecuta este script en el SQL Editor de tu Dashboard de Supabase
-- 1. Crear la tabla de productos
CREATE TABLE IF NOT EXISTS public.productos (
  id uuid DEFAULT gen_random_uuid() PRIMARY KEY,
  nombre text NOT NULL,
  descripcion text,
  imagen_url text,
  created_at timestamp with time zone DEFAULT timezone('utc'::text, now()) NOT NULL
);

-- Habilitar RLS (opcional pero recomendado)
ALTER TABLE public.productos ENABLE ROW LEVEL SECURITY;

-- Políticas para permitir lectura pública e inserción por el Service Role
CREATE POLICY "Lectura publica de productos" ON public.productos FOR
SELECT USING (true);

CREATE POLICY "Insercion de productos" ON public.productos FOR
INSERT
WITH
    CHECK (true);

CREATE POLICY "Actualizacion de productos" ON public.productos FOR
UPDATE USING (true);

-- 2. Crear el Bucket de Storage para las imágenes del catálogo
insert into
    storage.buckets (id, name, public)
values (
        'catalogo-imagenes',
        'catalogo-imagenes',
        true
    ) ON CONFLICT (id) DO NOTHING;

-- Dar permisos públicos para leer imágenes del bucket
create policy "Public Access" on storage.objects for
select using (
        bucket_id = 'catalogo-imagenes'
    );

-- Dar permisos para subir imágenes al bucket
create policy "Insert Access" on storage.objects for
insert
with
    check (
        bucket_id = 'catalogo-imagenes'
    );