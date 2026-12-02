import path from "path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  // Allow-list public SUPABASE_URL and SUPABASE_ANON_KEY alongside VITE_* vars
  // (e.g., Vercel's Supabase integration creates SUPABASE_URL without the VITE_ prefix).
  // Intentionally NOT using envPrefix: "SUPABASE_" so server secrets like SUPABASE_SERVICE_ROLE_KEY never bundle.
  const env = loadEnv(mode, process.cwd(), "");
  const supabaseUrl =
    process.env.VITE_SUPABASE_URL ||
    env.VITE_SUPABASE_URL ||
    process.env.SUPABASE_URL ||
    env.SUPABASE_URL ||
    "";
  const supabaseAnonKey =
    process.env.VITE_SUPABASE_ANON_KEY ||
    env.VITE_SUPABASE_ANON_KEY ||
    process.env.SUPABASE_ANON_KEY ||
    env.SUPABASE_ANON_KEY ||
    "";

  return {
    plugins: [react(), tailwindcss()],
    resolve: {
      alias: {
        "@": path.resolve(__dirname, "./src"),
      },
    },
    define: {
      __APP_SUPABASE_URL__: JSON.stringify(supabaseUrl.trim()),
      __APP_SUPABASE_ANON_KEY__: JSON.stringify(supabaseAnonKey.trim()),
    },
  };
});
