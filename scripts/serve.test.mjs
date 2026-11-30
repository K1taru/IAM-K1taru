import assert from 'node:assert/strict'
import { once } from 'node:events'
import test from 'node:test'

test('static server serves export pages and missing-page responses', async (context) => {
  const { server } = await import('./serve.mjs')
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  context.after(() => server.close())

  const address = server.address()
  assert.ok(address && typeof address === 'object')
  const baseUrl = `http://127.0.0.1:${address.port}`

  const page = await fetch(`${baseUrl}/`)
  assert.equal(page.status, 200)
  assert.match(page.headers.get('content-type') || '', /^text\/html/)

  const project = await fetch(`${baseUrl}/projects/raspy-monitor/`)
  assert.equal(project.status, 200)

  const missing = await fetch(`${baseUrl}/not-a-real-page`)
  assert.equal(missing.status, 404)
})

test('packaged server starts from the user unit working directory', async (context) => {
  const { spawn, execFileSync } = await import('node:child_process')
  const { mkdtemp, rm, symlink } = await import('node:fs/promises')
  const { tmpdir } = await import('node:os')
  const path = await import('node:path')
  const { createServer } = await import('node:net')
  const directory = await mkdtemp(path.join(tmpdir(), 'portfolio-unit-'))
  context.after(() => rm(directory, { recursive: true, force: true }))
  const release = path.join(directory, 'release')
  execFileSync('python3', ['scripts/pi/release.py', release], {
    env: { ...process.env, GITHUB_REPOSITORY: 'K1taru/Portfolio', GITHUB_SHA: 'a'.repeat(40),
      GITHUB_RUN_ID: '1', GITHUB_RUN_ATTEMPT: '1', SITE_URL: 'https://portfolio.k1taru.space',
      SITE_INDEXABLE: 'true' },
  })
  const current = path.join(directory, 'current')
  await symlink(release, current)
  const reservation = createServer().listen(0, '127.0.0.1')
  await once(reservation, 'listening')
  const { port } = reservation.address()
  await new Promise(resolve => reservation.close(resolve))
  const child = spawn(process.execPath, ['scripts/serve.mjs'], {
    cwd: current, env: { PORT: String(port) }, stdio: ['ignore', 'pipe', 'pipe'],
  })
  const stopped = once(child, 'exit')
  context.after(async () => { child.kill(); await stopped })
  await Promise.race([once(child.stdout, 'data', { signal: AbortSignal.timeout(5000) }),
    stopped.then(([code]) => { throw new Error(`Packaged server exited (${code})`) })])
  const page = await fetch(`http://127.0.0.1:${port}/`)
  assert.equal(page.status, 200)
  const { readFile } = await import('node:fs/promises')
  assert.deepEqual(Buffer.from(await page.arrayBuffer()), await readFile(path.join(release, 'Client/out/index.html')))
})
