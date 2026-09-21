-- =============================================================================
-- BOSS Chatbot — Complete Supabase Setup Script
-- Run this ONCE in: Supabase Dashboard → SQL Editor → New Query
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. Create the `threads` table
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.threads (
    id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID        NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    title       TEXT        DEFAULT NULL,
    pdf_name    TEXT        DEFAULT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS threads_user_id_idx
    ON public.threads (user_id, created_at DESC);

ALTER TABLE public.threads ENABLE ROW LEVEL SECURITY;

CREATE POLICY "threads_select_own"
ON public.threads FOR SELECT USING (auth.uid() = user_id);

CREATE POLICY "threads_insert_own"
ON public.threads FOR INSERT WITH CHECK (auth.uid() = user_id);

CREATE POLICY "threads_update_own"
ON public.threads FOR UPDATE USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);

CREATE POLICY "threads_delete_own"
ON public.threads FOR DELETE USING (auth.uid() = user_id);


-- -----------------------------------------------------------------------------
-- 2. Create the `pdf_documents` table (for Multi-PDF support)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.pdf_documents (
    id           UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id    TEXT        NOT NULL,
    user_id      UUID        NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    file_name    TEXT        NOT NULL,
    storage_path TEXT        NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS pdf_documents_thread_id_idx ON public.pdf_documents (thread_id);
CREATE INDEX IF NOT EXISTS pdf_documents_user_id_idx ON public.pdf_documents (user_id);

ALTER TABLE public.pdf_documents ENABLE ROW LEVEL SECURITY;

CREATE POLICY "pdf_documents_select_own"
ON public.pdf_documents FOR SELECT USING (auth.uid() = user_id);

CREATE POLICY "pdf_documents_insert_own"
ON public.pdf_documents FOR INSERT WITH CHECK (auth.uid() = user_id);

CREATE POLICY "pdf_documents_delete_own"
ON public.pdf_documents FOR DELETE USING (auth.uid() = user_id);


-- -----------------------------------------------------------------------------
-- 3. Storage bucket RLS Policies (`chat-pdfs` bucket)
-- (Make sure to create the bucket 'chat-pdfs' in Supabase Storage with Public: OFF)
-- -----------------------------------------------------------------------------
CREATE POLICY "storage_select_own" ON storage.objects FOR SELECT
USING (bucket_id = 'chat-pdfs' AND auth.uid()::text = (storage.foldername(name))[1]);

CREATE POLICY "storage_insert_own" ON storage.objects FOR INSERT
WITH CHECK (bucket_id = 'chat-pdfs' AND auth.uid()::text = (storage.foldername(name))[1]);

CREATE POLICY "storage_delete_own" ON storage.objects FOR DELETE
USING (bucket_id = 'chat-pdfs' AND auth.uid()::text = (storage.foldername(name))[1]);
