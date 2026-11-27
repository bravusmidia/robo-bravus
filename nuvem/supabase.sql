-- Memoria do Robo Bravus no Supabase
-- Schema separado (robo), nao exposto pela API. Acesso so pelas funcoes robo_* com o codigo secreto do robo.
create schema if not exists robo;
revoke all on schema robo from public, anon, authenticated;

create table if not exists robo.chave (id int primary key default 1 check (id = 1), token text not null);
insert into robo.chave (token) values (encode(extensions.gen_random_bytes(18), 'hex')) on conflict (id) do nothing;

create table if not exists robo.ensinamentos (
  id bigint generated always as identity primary key,
  pergunta text not null,
  pergunta_norm text not null unique,
  resposta text not null,
  criado_em timestamptz not null default now(),
  atualizado_em timestamptz not null default now()
);

create table if not exists robo.conhecimento (
  id bigint generated always as identity primary key,
  fonte text not null,
  pagina int,
  trecho text not null,
  trecho_norm text not null,
  tsv tsvector generated always as (to_tsvector('portuguese', trecho_norm)) stored,
  criado_em timestamptz not null default now()
);
create index if not exists conhecimento_tsv_idx on robo.conhecimento using gin (tsv);
create index if not exists conhecimento_fonte_idx on robo.conhecimento (fonte);

create table if not exists robo.conversas (
  id bigint generated always as identity primary key,
  quando timestamptz not null default now(),
  pergunta text not null,
  resposta text,
  origem text
);

alter table robo.chave enable row level security;
alter table robo.ensinamentos enable row level security;
alter table robo.conhecimento enable row level security;
alter table robo.conversas enable row level security;

create or replace function robo.ok(p_token text) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from robo.chave where token = p_token);
$$;

create or replace function public.robo_ensinar(p_token text, p_pergunta text, p_pergunta_norm text, p_resposta text)
returns boolean language plpgsql security definer set search_path = '' as $$
begin
  if not robo.ok(p_token) then return false; end if;
  insert into robo.ensinamentos (pergunta, pergunta_norm, resposta)
  values (left(p_pergunta, 500), left(p_pergunta_norm, 500), left(p_resposta, 2000))
  on conflict (pergunta_norm) do update set resposta = excluded.resposta, pergunta = excluded.pergunta, atualizado_em = now();
  return true;
end $$;

create or replace function public.robo_esquecer(p_token text, p_pergunta_norm text)
returns int language plpgsql security definer set search_path = '' as $$
declare n int;
begin
  if not robo.ok(p_token) then return -1; end if;
  delete from robo.ensinamentos where pergunta_norm = p_pergunta_norm;
  get diagnostics n = row_count;
  return n;
end $$;

create or replace function public.robo_ensinamentos(p_token text)
returns table (pergunta text, pergunta_norm text, resposta text)
language plpgsql stable security definer set search_path = '' as $$
begin
  if not robo.ok(p_token) then return; end if;
  return query select e.pergunta, e.pergunta_norm, e.resposta from robo.ensinamentos e order by e.id;
end $$;

create or replace function public.robo_aprender_trechos(p_token text, p_fonte text, p_trechos jsonb)
returns int language plpgsql security definer set search_path = '' as $$
declare n int;
begin
  if not robo.ok(p_token) then return -1; end if;
  insert into robo.conhecimento (fonte, pagina, trecho, trecho_norm)
  select left(p_fonte, 300), (t->>'pagina')::int, left(t->>'trecho', 4000), left(t->>'norm', 4000)
  from jsonb_array_elements(p_trechos) t
  where coalesce(t->>'trecho', '') <> '';
  get diagnostics n = row_count;
  return n;
end $$;

create or replace function public.robo_apagar_fonte(p_token text, p_fonte text)
returns int language plpgsql security definer set search_path = '' as $$
declare n int;
begin
  if not robo.ok(p_token) then return -1; end if;
  delete from robo.conhecimento where fonte = p_fonte;
  get diagnostics n = row_count;
  return n;
end $$;

create or replace function public.robo_fontes(p_token text)
returns table (fonte text, trechos bigint)
language plpgsql stable security definer set search_path = '' as $$
begin
  if not robo.ok(p_token) then return; end if;
  return query select c.fonte, count(*) from robo.conhecimento c group by c.fonte order by c.fonte;
end $$;

-- texto ja chega sem acento e em minusculas; qualquer palavra conta, as mais relevantes primeiro
create or replace function public.robo_buscar(p_token text, p_texto text, p_limite int default 3)
returns table (fonte text, pagina int, trecho text, nota real)
language plpgsql stable security definer set search_path = '' as $$
declare q tsquery;
begin
  if not robo.ok(p_token) then return; end if;
  q := websearch_to_tsquery('portuguese', regexp_replace(trim(p_texto), '\s+', ' or ', 'g'));
  if q is null or q::text = '' then return; end if;
  return query
    select c.fonte, c.pagina, c.trecho, ts_rank_cd(c.tsv, q, 32)::real as nota
    from robo.conhecimento c
    where c.tsv @@ q
    order by nota desc
    limit least(greatest(p_limite, 1), 10);
end $$;

create or replace function public.robo_registrar(p_token text, p_pergunta text, p_resposta text, p_origem text)
returns boolean language plpgsql security definer set search_path = '' as $$
begin
  if not robo.ok(p_token) then return false; end if;
  insert into robo.conversas (pergunta, resposta, origem) values (left(p_pergunta, 1000), left(p_resposta, 3000), left(p_origem, 40));
  delete from robo.conversas where quando < now() - interval '180 days';
  return true;
end $$;

create or replace function public.robo_conversas(p_token text, p_limite int default 20)
returns table (quando timestamptz, pergunta text, resposta text)
language plpgsql stable security definer set search_path = '' as $$
begin
  if not robo.ok(p_token) then return; end if;
  return query select c.quando, c.pergunta, c.resposta from robo.conversas c order by c.id desc limit least(greatest(p_limite,1),100);
end $$;

revoke all on function robo.ok(text) from public, anon, authenticated;
revoke all on function public.robo_ensinar(text,text,text,text), public.robo_esquecer(text,text), public.robo_ensinamentos(text),
  public.robo_aprender_trechos(text,text,jsonb), public.robo_apagar_fonte(text,text), public.robo_fontes(text),
  public.robo_buscar(text,text,int), public.robo_registrar(text,text,text,text), public.robo_conversas(text,int) from public;
grant execute on function public.robo_ensinar(text,text,text,text), public.robo_esquecer(text,text), public.robo_ensinamentos(text),
  public.robo_aprender_trechos(text,text,jsonb), public.robo_apagar_fonte(text,text), public.robo_fontes(text),
  public.robo_buscar(text,text,int), public.robo_registrar(text,text,text,text), public.robo_conversas(text,int) to anon, authenticated;
