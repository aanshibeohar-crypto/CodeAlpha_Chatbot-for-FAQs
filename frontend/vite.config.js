import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5180,
    strictPort: true,
    hmr: { host: "127.0.0.1", clientPort: 5180 }
  },
  preview: {
    host: "127.0.0.1",
    port: 4180,
    strictPort: true
  },
  optimizeDeps: {
    include: ["react", "react-dom"]
  }
});
