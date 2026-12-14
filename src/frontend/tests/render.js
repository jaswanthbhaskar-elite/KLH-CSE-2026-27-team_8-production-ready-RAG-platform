// Renders real .jsx components to HTML for tests, using the project's own Vite (no new dependency).
// Vite compiles the JSX in memory; react-dom/server turns the element into a string. No browser and no DOM.
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

let serverPromise = null

function server() {
  serverPromise ??= createServer({
    configFile: false,
    plugins: [],
    appType: 'custom',
    logLevel: 'silent',
    server: { middlewareMode: true, hmr: false, watch: null },
    esbuild: false,
    oxc: { jsx: { runtime: 'automatic' } },
    optimizeDeps: { noDiscovery: true, include: [] },
  })
  return serverPromise
}

export async function load(path) {
  return (await server()).ssrLoadModule(path)
}

export async function render(path, props = {}, exportName = 'default') {
  const mod = await load(path)
  return renderToStaticMarkup(createElement(mod[exportName], props))
}

export async function closeRenderer() {
  if (serverPromise) await (await serverPromise).close()
  serverPromise = null
}
