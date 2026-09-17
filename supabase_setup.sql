-- =============================================================================
-- XYZ AI Assistant — Supabase Setup Script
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

-- Index for fast per-user queries (the most common read pattern)
CREATE INDEX IF NOT EXISTS threads_user_id_idx
    ON public.threads (user_id, created_at DESC);

-- -----------------------------------------------------------------------------
-- 2. Enable Row-Level Security
-- -----------------------------------------------------------------------------
ALTER TABLE public.threads ENABLE ROW LEVEL SECURITY;

-- -----------------------------------------------------------------------------
-- 3. RLS Policies
-- All policies scope access to auth.uid() = user_id.
-- The backend uses the service-role key for writes, so these policies act as
-- a last-line-of-defence for any direct client access.
-- -----------------------------------------------------------------------------

-- SELECT: users see only their own threads
CREATE POLICY "threads_select_own"
ON public.threads
FOR SELECT
USING (auth.uid() = user_id);

-- INSERT: users can only insert rows for themselves
CREATE POLICY "threads_insert_own"
ON public.threads
FOR INSERT
WITH CHECK (auth.uid() = user_id);

-- UPDATE: users can only update their own threads
CREATE POLICY "threads_update_own"
ON public.threads
FOR UPDATE
USING (auth.uid() = user_id)
WITH CHECK (auth.uid() = user_id);

-- DELETE: users can only delete their own threads
CREATE POLICY "threads_delete_own"
ON public.threads
FOR DELETE
USING (auth.uid() = user_id);

-- =============================================================================
-- Verification — run after the above to confirm everything is set up correctly.
-- =============================================================================

-- Check table exists
SELECT column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema = 'public' AND table_name = 'threads'
ORDER BY ordinal_position;

-- Check RLS is enabled
SELECT relname, relrowsecurity
FROM pg_class
WHERE relname = 'threads';

-- Check policies
SELECT policyname, cmd, qual
FROM pg_policies
WHERE tablename = 'threads';
