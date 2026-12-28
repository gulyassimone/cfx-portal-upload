import fs from 'fs'
import os from 'os'
import path from 'path'
import { createHash } from 'crypto'
import {
  manifestReferences,
  selectRuntimeFiles
} from '../src/packaging/manifest'
import {
  createRuntimePackage,
  inspectRuntimeTar
} from '../src/packaging/runtime'
import { writeResourceZip } from '../src/packaging/archive'
import { verifyReadableLua, inspectResourceZip } from '../src/packaging/inspect'

let directory: string
let root: string
const originalTemp = process.env.RUNNER_TEMP
beforeEach(() => {
  directory = fs.mkdtempSync(path.join(os.tmpdir(), 'cfx-runtime-test-'))
  root = path.join(directory, 'source')
  fs.mkdirSync(root)
  process.env.RUNNER_TEMP = directory
})
afterEach(() => {
  if (originalTemp === undefined) delete process.env.RUNNER_TEMP
  else process.env.RUNNER_TEMP = originalTemp
  fs.rmSync(directory, { recursive: true, force: true })
})
function write(file: string, content = 'runtime data'): void {
  const target = path.join(root, file)
  fs.mkdirSync(path.dirname(target), { recursive: true })
  fs.writeFileSync(target, content)
}
function manifest(content: string): void {
  write(
    'fxmanifest.lua',
    `fx_version 'cerulean'\ngame 'gta5'\nversion '1.2.3'\n${content}`
  )
}

test('parses Lua declarations, tables, constants and chained data_file calls without executing Lua', () => {
  expect(
    manifestReferences(`
    -- client_script 'not-real.lua'
    description "server_script 'not-real-either.lua'"
    local folder = 'client/'
    local shared = {'shared/config.lua', '@ox_lib/init.lua'}
    client_scripts { folder .. '**.lua', [=[client/árvíz.lua]=] }
    shared_scripts(shared)
    files {'web/build/**'}
    ui_page 'web/build/index.html'
    data_file 'HANDLING_FILE' 'data/*.meta'
    escrow_ignore {'not-an-inclusion-rule.lua'}
    dependency 'other-resource'
    ui_page 'https://example.invalid/ui'
  `)
  ).toEqual([
    'client/**.lua',
    'client/árvíz.lua',
    'shared/config.lua',
    'web/build/**',
    'web/build/index.html',
    'data/*.meta'
  ])
})

test('selects runtime files and the two SQL files while excluding development content', () => {
  manifest(
    "client_scripts {'client/**.lua'}\nshared_script 'shared/config.lua'\nfiles {'web/build/**/*'}\nui_page 'web/build/index.html'"
  )
  for (const file of [
    'client/main.lua',
    'client/nested/util.lua',
    'shared/config.lua',
    'web/build/index.html',
    'web/build/assets/app.js',
    'web/build/assets/app.css',
    'install/schema.sql',
    'install/seed.sql'
  ])
    write(file)
  for (const file of [
    'README.md',
    'web/src/App.tsx',
    'web/build/assets/app.js.map',
    'node_modules/pkg/index.js',
    'tests/run.lua',
    'package.json',
    'install/notes.txt'
  ])
    write(file)
  expect(selectRuntimeFiles(root, 'web/build')).toEqual([
    'client/main.lua',
    'client/nested/util.lua',
    'fxmanifest.lua',
    'install/schema.sql',
    'install/seed.sql',
    'shared/config.lua',
    'web/build/assets/app.css',
    'web/build/assets/app.js',
    'web/build/index.html'
  ])
})

test('SQL files are optional and stream assets are preserved without explicit file directives', () => {
  manifest("this_is_a_map 'yes'\nshared_script '@external/init.lua'")
  write('stream/map.ymap')
  write('stream/map.ytyp')
  expect(selectRuntimeFiles(root)).toEqual([
    'fxmanifest.lua',
    'stream/map.ymap',
    'stream/map.ytyp'
  ])
})

test('resolves data_file directories and CFX recursive glob syntax', () => {
  manifest("data_file 'AUDIO_WAVEPACK' 'audio/waves'\nserver_script '**.lua'")
  write('audio/waves/sample.awc')
  write('server/deep/main.lua')
  expect(selectRuntimeFiles(root)).toContain('audio/waves/sample.awc')
  expect(selectRuntimeFiles(root)).toContain('server/deep/main.lua')
})

test.each([
  "server_script '../outside.lua'",
  "file '/etc/passwd'",
  "file 'README.md'",
  "client_script 'missing/*.lua'"
])('rejects unsafe, forbidden or missing references: %s', declaration => {
  manifest(declaration)
  write('README.md')
  expect(() => selectRuntimeFiles(root)).toThrow()
})

test.each([
  "if true then client_script 'client.lua' end",
  'client_scripts getFiles()',
  "local f = os.execute('anything')\nclient_script f"
])(
  'rejects dynamic manifests rather than silently dropping their files: %s',
  declaration => {
    expect(() => manifestReferences(declaration)).toThrow()
  }
)

test('rejects symlinked SQL files instead of following them', () => {
  manifest('')
  write('outside.sql')
  fs.mkdirSync(path.join(root, 'install'))
  fs.symlinkSync(
    path.join(root, 'outside.sql'),
    path.join(root, 'install/schema.sql')
  )
  expect(() => selectRuntimeFiles(root)).toThrow('Symlink')
})

test('packages ZIP and TAR with exactly the same runtime files and original bytes', async () => {
  manifest("server_script 'server.lua'")
  write('server.lua', 'print("server")')
  write('install/schema.sql', 'CREATE TABLE example (id INTEGER);')
  write('README.md', 'must not ship')
  const built = await createRuntimePackage(root, 'different_resource')
  const inspected = await inspectResourceZip(
    built.zipPath,
    'different_resource'
  )
  const tarHashes = await inspectRuntimeTar(
    path.join(built.directory, 'different_resource.tar.gz')
  )
  expect(inspected.files).toEqual([
    'different_resource/fxmanifest.lua',
    'different_resource/install/schema.sql',
    'different_resource/server.lua'
  ])
  expect(tarHashes).toEqual(inspected.hashes)
  for (const name of inspected.files) {
    const relative = name.slice('different_resource/'.length)
    expect(inspected.hashes[name]).toBe(
      createHash('sha256')
        .update(fs.readFileSync(path.join(root, relative)))
        .digest('hex')
    )
  }
  expect(fs.existsSync(path.join(built.directory, 'staging'))).toBe(false)
  expect(fs.readFileSync(path.join(root, 'README.md'), 'utf8')).toBe(
    'must not ship'
  )
})

test('ignores nested development dependencies, including their symlinks', () => {
  manifest("file 'web/build/index.html'")
  write('web/build/index.html')
  write('web/node_modules/pkg/index.js')
  fs.symlinkSync(
    '/missing-development-dependency',
    path.join(root, 'web/node_modules/link')
  )
  expect(selectRuntimeFiles(root)).toEqual([
    'fxmanifest.lua',
    'web/build/index.html'
  ])
})

test('packages virtual audio metadata and leaves base-game mounts external', () => {
  manifest(`files {'audio/test.dat151.rel', 'stream/shell.ytyp'}
    data_file 'AUDIO_GAMEDATA' 'audio/test.dat'
    data_file 'DLC_ITYP_REQUEST' 'x64c:/levels/gta5/interiors/test.ytyp'`)
  write('audio/test.dat151.rel')
  write('stream/shell.ytyp')
  expect(selectRuntimeFiles(root)).toEqual([
    'audio/test.dat151.rel',
    'fxmanifest.lua',
    'stream/shell.ytyp'
  ])
})

test('accepts a safe dotted resource directory while retaining path traversal guards', async () => {
  manifest("server_script 'server.lua'")
  write('server.lua', 'return true')
  const packaged = await createRuntimePackage(root, 'nv_sit_on_every_chair-1.1')
  expect(packaged.result.files).toContain(
    'nv_sit_on_every_chair-1.1/server.lua'
  )
  await expect(createRuntimePackage(root, '../escape')).rejects.toThrow()
})

test('implicit streaming omits preview images but preserves declared images and game assets', () => {
  manifest("files {'stream/ui/declared.png'}")
  for (const file of [
    'stream/preview.png',
    'stream/preview.JPG',
    'stream/preview.jpeg',
    'stream/preview.gif',
    'stream/preview.webp',
    'stream/ui/declared.png',
    'stream/anim.ycd',
    'stream/prop.ydr',
    'stream/texture.ytd'
  ])
    write(file)
  expect(selectRuntimeFiles(root)).toEqual([
    'fxmanifest.lua',
    'stream/anim.ycd',
    'stream/prop.ydr',
    'stream/texture.ytd',
    'stream/ui/declared.png'
  ])
})

test('ships provider modules and dynamic server data without changing client declarations', () => {
  manifest(
    "server_script 'main.lua'\nescrow_ignore {'server/durable_queue.lua'}"
  )
  write('main.lua', "require('modules.bridge.server')")
  write('server/durable_queue.lua')
  write('modules/bridge/server.lua')
  write('server/config/bank_locations.json')
  write('tests/server/test.lua')
  write('server/.env')
  write('server/secrets.json')
  expect(selectRuntimeFiles(root)).toEqual([
    'fxmanifest.lua',
    'main.lua',
    'modules/bridge/server.lua',
    'server/config/bank_locations.json',
    'server/durable_queue.lua'
  ])
})

test('rejects a missing literal local data dependency', () => {
  manifest("server_script 'main.lua'")
  write(
    'main.lua',
    "LoadResourceFile(GetCurrentResourceName(), 'server/config/bank_locations.json')"
  )
  expect(() => selectRuntimeFiles(root)).toThrow(
    'server/config/bank_locations.json'
  )
})

test('follows a literal module outside standard folders and rejects missing server modules', () => {
  manifest("server_script 'main.lua'")
  write('main.lua', "require 'custom.nested.loader'")
  write('custom/nested/loader.lua', "require('server.required')")
  expect(() => selectRuntimeFiles(root)).toThrow('server.required')
  write('server/required.lua')
  expect(selectRuntimeFiles(root)).toContain('custom/nested/loader.lua')
})

test('keeps literal imports readable and verifies Cfx output before publish', async () => {
  manifest("server_script 'main.lua'\nescrow_ignore {'data/*.lua'}")
  const original = fs.readFileSync(path.join(root, 'fxmanifest.lua'), 'utf8')
  write(
    'main.lua',
    `require 'server.api'
    lib.load('server.catalog')
    LoadResourceFile(cache.resource, 'shared/config.lua')
    -- require 'server.private'
    local text = "require 'server.private'"
    lib.load('@other/data/crafting')`
  )
  write('server/api.lua', "require('server.extra')")
  for (const file of [
    'server/extra.lua',
    'server/catalog.lua',
    'shared/config.lua',
    'data/items.lua',
    'server/private.lua'
  ])
    write(file, 'return {}')
  const { zipPath } = await createRuntimePackage(root, 'demo')
  expect(fs.readFileSync(path.join(root, 'fxmanifest.lua'), 'utf8')).toBe(
    original
  )
  const processed = path.join(directory, 'processed.zip')
  const process = async (): Promise<void> => {
    await writeResourceZip(root, processed, 'demo')
    return verifyReadableLua(zipPath, processed, 'demo')
  }
  write('server/private.lua', 'FXAP\x01')
  await process()
  for (const file of [
    'server/api.lua',
    'server/extra.lua',
    'server/catalog.lua',
    'shared/config.lua',
    'data/items.lua'
  ]) {
    const source = fs.readFileSync(path.join(root, file), 'utf8')
    write(file, 'FXAP\x01')
    await expect(process()).rejects.toThrow(file)
    write(file, source)
  }
  fs.unlinkSync(path.join(root, 'server/catalog.lua'))
  await expect(process()).rejects.toThrow('server/catalog.lua')
})
