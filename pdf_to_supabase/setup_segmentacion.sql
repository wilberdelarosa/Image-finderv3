-- Segmentación de catálogos por dominio
create table if not exists public.catalogo_segmentos (
  id uuid primary key default gen_random_uuid(),
  codigo text not null unique,
  nombre text not null,
  descripcion text,
  created_at timestamptz not null default now()
);

create table if not exists public.catalogo_productos_segmentados (
  id uuid primary key default gen_random_uuid(),
  segmento_codigo text not null references public.catalogo_segmentos(codigo) on update cascade,
  categoria text not null default 'otros',
  nombre text not null,
  descripcion text,
  modelo text,
  imagen_url text not null,
  source_document text not null,
  source_page integer not null,
  raw_text text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique(segmento_codigo, imagen_url)
);

create index if not exists idx_catalogo_prod_seg_segmento on public.catalogo_productos_segmentados(segmento_codigo);
create index if not exists idx_catalogo_prod_seg_categoria on public.catalogo_productos_segmentados(categoria);
create index if not exists idx_catalogo_prod_seg_source_doc on public.catalogo_productos_segmentados(source_document);

alter table public.catalogo_segmentos enable row level security;
alter table public.catalogo_productos_segmentados enable row level security;

create policy if not exists "segmentos lectura publica"
  on public.catalogo_segmentos
  for select
  using (true);

create policy if not exists "segmentos insercion"
  on public.catalogo_segmentos
  for insert
  with check (true);

create policy if not exists "segmentos actualizacion"
  on public.catalogo_segmentos
  for update
  using (true);

create policy if not exists "prod seg lectura publica"
  on public.catalogo_productos_segmentados
  for select
  using (true);

create policy if not exists "prod seg insercion"
  on public.catalogo_productos_segmentados
  for insert
  with check (true);

create policy if not exists "prod seg actualizacion"
  on public.catalogo_productos_segmentados
  for update
  using (true);
