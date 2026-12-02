import { createClient } from "@supabase/supabase-js";

declare const __APP_SUPABASE_URL__: string | undefined;
declare const __APP_SUPABASE_ANON_KEY__: string | undefined;

const fallbackUrl = typeof __APP_SUPABASE_URL__ !== "undefined" ? __APP_SUPABASE_URL__ : "";
const fallbackAnonKey = typeof __APP_SUPABASE_ANON_KEY__ !== "undefined" ? __APP_SUPABASE_ANON_KEY__ : "";

const configuredUrl = (import.meta.env.VITE_SUPABASE_URL || fallbackUrl || "").trim();
const configuredAnonKey = (import.meta.env.VITE_SUPABASE_ANON_KEY || fallbackAnonKey || "").trim();

export const isSupabaseConfigured = Boolean(
  configuredUrl &&
    configuredAnonKey &&
    !configuredUrl.includes("your-project.supabase.co") &&
    configuredAnonKey !== "your-supabase-anon-key"
);

const supabaseUrl = isSupabaseConfigured ? configuredUrl : "https://your-project.supabase.co";
const supabaseAnonKey = isSupabaseConfigured ? configuredAnonKey : "your-supabase-anon-key";

if (!isSupabaseConfigured) {
  console.warn("VITE_SUPABASE_URL / VITE_SUPABASE_ANON_KEY not configured. Set them in .env or hosting environment.");
}

export const supabase = createClient(supabaseUrl, supabaseAnonKey, {
  auth: {
    persistSession: true,
    autoRefreshToken: true,
    detectSessionInUrl: true,
  },
});
