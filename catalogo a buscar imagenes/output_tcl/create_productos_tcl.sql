create table if not exists public.productos_tcl (
  id bigserial primary key,
    sku text,
  nombre text not null,
  descripcion text,
  marca text,
    modelo text not null,
  categoria text,
  price_text text,
  image_url text,
  image_path text,
  source_document text not null,
    source_page integer not null,
  search_query text,
  status text default 'ok',
  confidence numeric(5,2) default 0.75,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_productos_tcl_modelo on public.productos_tcl(modelo);
create index if not exists idx_productos_tcl_status on public.productos_tcl(status);
create index if not exists idx_productos_tcl_source_document on public.productos_tcl(source_document);

create unique index if not exists ux_productos_tcl_doc_model
    on public.productos_tcl(source_document, modelo, source_page);