/** Console 入口（T106）：只挂载 AppShell，凭据与状态全部留在内存。 */

import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import { AppShell } from './AppShell'
import './tokens.css'

const container = document.getElementById('root')
if (!container) {
  throw new Error('missing #root: product.html must keep the container element')
}

createRoot(container).render(
  <StrictMode>
    <AppShell />
  </StrictMode>,
)
