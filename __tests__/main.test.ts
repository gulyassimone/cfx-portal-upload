import * as core from '@actions/core'
import axios from 'axios'
import puppeteer from 'puppeteer'
import { Browser } from 'puppeteer'
import fs from 'fs'
import os from 'os'
import path from 'path'
import { run } from '../src/main'
import { deployAsset, downloadAsset } from '../src/deploy'
import { preparePuppeteer, resolveAssetId, findAssetId } from '../src/utils'

jest.mock('axios')
jest.mock('../src/deploy', () => ({
  deployAsset: jest.fn(),
  downloadAsset: jest.fn(),
  rollbackToServer: jest.fn()
}))
jest.mock('../src/utils', () => ({
  ...jest.requireActual<typeof import('../src/utils')>('../src/utils'),
  preparePuppeteer: jest.fn(),
  resolveAssetId: jest.fn(),
  findAssetId: jest.fn()
}))

let post: jest.SpiedFunction<typeof axios.post>
let directory: string
let inputs: Record<string, string>
const uploadPlan = {
  parts: [
    {
      part_number: 1,
      byte_range_start: 0,
      byte_range_end: 5,
      url: 'https://storage.invalid/part1'
    },
    {
      part_number: 2,
      byte_range_start: 5,
      byte_range_end: 11,
      url: 'https://storage.invalid/part2'
    }
  ]
}
const uploadedParts = [
  { part_number: 1, etag: '"part1"' },
  { part_number: 2, etag: '"part2"' }
]
const page = {
  goto: jest.fn(),
  evaluate: jest.fn(),
  url: jest.fn(() => 'https://portal.cfx.re')
}
const browser = {
  newPage: jest.fn().mockResolvedValue(page),
  close: jest.fn(),
  setCookie: jest.fn(),
  cookies: jest.fn().mockResolvedValue([])
}

beforeEach(() => {
  jest.clearAllMocks()
  directory = fs.mkdtempSync(path.join(os.tmpdir(), 'cfx-upload-test-'))
  const zip = path.join(directory, 'resource.zip')
  fs.writeFileSync(zip, 'zip fixture')
  inputs = {
    chunkSize: '1024',
    maxRetries: '1',
    cookie: 'test-cookie',
    assetName: 'sa_garage',
    zipPath: zip,
    makeZip: 'false',
    deploy: 'true',
    deploy_path: '/test/resources',
    ssh_host: 'example.invalid',
    ssh_user: 'test',
    ssh_key: 'test-key'
  }
  jest.spyOn(core, 'getInput').mockImplementation(name => inputs[name] || '')
  jest.spyOn(core, 'info').mockImplementation(() => {})
  jest.spyOn(core, 'debug').mockImplementation(() => {})
  jest.spyOn(core, 'setFailed').mockImplementation(() => {})
  jest
    .spyOn(puppeteer, 'launch')
    .mockResolvedValue(browser as unknown as Browser)
  page.evaluate.mockResolvedValue({ url: 'https://forum.cfx.re/login' })
  ;(resolveAssetId as jest.Mock).mockResolvedValue('7')
  ;(findAssetId as jest.Mock).mockResolvedValue(undefined)
  jest.mocked(axios.put).mockImplementation(async (url: string, stream) => {
    for await (const chunk of stream as fs.ReadStream) void chunk
    return {
      headers: { etag: url.endsWith('part1') ? '"part1"' : '"part2"' }
    } as any
  })
  post = jest.spyOn(axios, 'post').mockImplementation(
    async (url: string) =>
      await Promise.resolve({
        data: url.endsWith('/re-upload')
          ? { asset_id: 7, version_id: 102, errors: null }
          : url.endsWith('/upload')
            ? uploadPlan
            : {}
      })
  )
})

test('creates a missing asset with the Portal version-scoped upload flow', async () => {
  inputs.assetVersion = '2.0.0'
  inputs.deploy = 'false'
  delete inputs.deploy_path
  post.mockImplementation(
    async (url: string) =>
      ({
        data: url.endsWith('/me/assets')
          ? { asset_id: 19, version_id: 42 }
          : url.endsWith('/upload')
            ? uploadPlan
            : {}
      }) as any
  )
  await run()
  expect(core.setFailed).not.toHaveBeenCalled()
  expect(post).toHaveBeenCalledWith(
    'https://portal-api.cfx.re/v1/me/assets',
    expect.objectContaining({ name: 'sa_garage', version: '2.0.0' }),
    expect.any(Object)
  )
  expect(post).toHaveBeenCalledWith(
    'https://portal-api.cfx.re/v1/assets/19/versions/42/upload/finalize',
    { uploaded_parts: uploadedParts },
    expect.any(Object)
  )
})

afterEach(() => {
  fs.rmSync(directory, { recursive: true, force: true })
  jest.restoreAllMocks()
})

test('invalid chunk size fails without uploading and closes the mocked browser', async () => {
  inputs.chunkSize = 'invalid'
  await run()
  expect(core.setFailed).toHaveBeenCalledWith(
    'Invalid chunk size. Must be a number.'
  )
  expect(post).not.toHaveBeenCalled()
  expect(browser.close).toHaveBeenCalled()
})

test('single ZIP upload passes its returned version identity into deployment', async () => {
  inputs.createIfMissing = 'false'
  await run()
  expect(preparePuppeteer).toHaveBeenCalled()
  expect(page.goto).toHaveBeenCalledWith(
    'https://portal-api.cfx.re/v1/auth/discourse?return=',
    {
      waitUntil: 'domcontentloaded',
      timeout: 60000
    }
  )
  expect(core.setFailed).not.toHaveBeenCalled()
  expect(post).toHaveBeenCalledWith(
    'https://portal-api.cfx.re/v1/assets/7/versions/102/upload/finalize',
    { uploaded_parts: uploadedParts },
    expect.any(Object)
  )
  expect(deployAsset).toHaveBeenCalledWith(
    '',
    'sa_garage',
    expect.objectContaining({ enabled: true }),
    { assetId: 7, versionId: 102 }
  )
  expect(browser.close).toHaveBeenCalled()
})

test('missing version ID prevents chunk upload and deployment', async () => {
  inputs.createIfMissing = 'false'
  post.mockResolvedValue({
    data: { asset_id: 7, errors: null }
  })
  await run()
  expect(core.setFailed).toHaveBeenCalledWith(
    expect.stringContaining('version_id')
  )
  expect(post).toHaveBeenCalledTimes(1)
  expect(deployAsset).not.toHaveBeenCalled()
})

test('exports the exact processed version without SSH and records its checksum', async () => {
  inputs.createIfMissing = 'false'
  inputs.deploy = 'false'
  inputs.exportProcessed = 'true'
  delete inputs.deploy_path
  const processed = path.join(directory, 'processed.zip')
  fs.writeFileSync(processed, 'processed archive')
  jest.mocked(downloadAsset).mockResolvedValue(processed)
  const output = jest.spyOn(core, 'setOutput').mockImplementation(() => {})
  await run()
  expect(core.setFailed).not.toHaveBeenCalled()
  expect(downloadAsset).toHaveBeenCalledWith('', 'sa_garage', {
    assetId: 7,
    versionId: 102
  })
  expect(output).toHaveBeenCalledWith('processedZipPath', processed)
  expect(output).toHaveBeenCalledWith(
    'processedZipSha256',
    expect.stringMatching(/^[a-f0-9]{64}$/)
  )
  expect(output).toHaveBeenCalledWith('uploadedVersionId', 102)
  expect(deployAsset).not.toHaveBeenCalled()
})

test.each(['true', 'false'])(
  're-upload with createIfMissing=%s uses the returned version and server part plan',
  async createIfMissing => {
    inputs.createIfMissing = createIfMissing
    inputs.assetVersion = '1.9.1'
    inputs.chunkSize = '4'
    jest.mocked(findAssetId).mockResolvedValue('7')
    await run()
    expect(core.setFailed).not.toHaveBeenCalled()
    expect(post.mock.calls.map(call => call[0])).toEqual([
      'https://portal-api.cfx.re/v1/assets/7/re-upload',
      'https://portal-api.cfx.re/v1/assets/7/versions/102/upload',
      'https://portal-api.cfx.re/v1/assets/7/versions/102/upload/finalize'
    ])
    expect(post.mock.calls[0][1]).toEqual(
      expect.objectContaining({ version: '1.9.1' })
    )
    expect(axios.put).toHaveBeenCalledTimes(2)
  }
)

test('missing deploy_path blocks deployment before uploading', async () => {
  delete inputs.deploy_path
  await run()
  expect(core.setFailed).toHaveBeenCalledWith(
    'deploy_path is required for deployment or rollback.'
  )
  expect(post).not.toHaveBeenCalled()
  expect(deployAsset).not.toHaveBeenCalled()
})

test('opt-in cleanup deletes the oldest safe version before initializing re-upload', async () => {
  inputs.createIfMissing = 'false'
  inputs.deploy = 'false'
  inputs.pruneOldestVersion = 'true'
  jest.mocked(axios.get).mockResolvedValue({
    status: 200,
    data: {
      id: 7,
      name: 'sa_garage',
      versions: [
        { id: 100, state: 'active', packs: [{ id: 1, game: 'gta5' }] },
        { id: 101, state: 'active', packs: [{ id: 2, game: 'gta5' }] }
      ]
    }
  } as any)
  jest.mocked(axios.delete).mockResolvedValue({ status: 204 } as any)

  await run()

  expect(core.setFailed).not.toHaveBeenCalled()
  expect(axios.delete).toHaveBeenCalledWith(
    'https://portal-api.cfx.re/v1/assets/7/versions/100',
    expect.any(Object)
  )
  expect(jest.mocked(axios.delete).mock.invocationCallOrder[0]).toBeLessThan(
    post.mock.invocationCallOrder[0]
  )
})
