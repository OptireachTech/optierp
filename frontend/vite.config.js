import { fileURLToPath, URL } from "node:url";
import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
export default defineConfig({
    plugins: [vue()],
    resolve: {
        alias: {
            "@": fileURLToPath(new URL("./src", import.meta.url)),
        },
    },
    server: {
        port: 5173,
        proxy: {
            // Backend runs on :8000 in local dev (uvicorn) and docker-compose. 127.0.0.1, not
            // "localhost": on Windows "localhost" resolves to ::1 first, where Docker Desktop's
            // published port can sit in front of a different database than the local uvicorn.
            "/api": { target: "http://127.0.0.1:8000", changeOrigin: true },
        },
    },
});
