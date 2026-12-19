import axios from 'axios'
import * as core from '@actions/core'
import { mkdtempSync, writeFileSync, rmSync } from 'fs'
import { tmpdir } from 'os'
import { join } from 'path'
import { ReadStream } from 'fs'
import { uploadVersionFile } from '../src/portal-upload'

jest.mock('axios')

let directory: string
let zip: string
const version = { assetId: 7, versionId: 102 }
const parts = [
  {
    part_number: 1,
    byte_range_start: 0,
    byte_range_end: 3,
    url: 'https://storage.invalid/one?signature=secret'
  },
  {
    part_number: 2,
    byte_range_start: 3,
    byte_range_end: 10,
    url: 'https://storage.invalid/two?signature=secret'
  }
]
let bodies: Buffer[]

beforeEach(() => {
  jest.resetAllMocks()
  jest.spyOn(core, 'info').mockImplementation(() => {})
  jest.spyOn(core, 'error').mockImplementation(() => {})
  directory = mkdtempSync(join(tmpdir(), 'cfx-parts-'))
  zip = join(directory, 'resource.zip')
  writeFileSync(zip, '0123456789')
  bodies = []
  jest.mocked(axios.post).mockResolvedValue({ data: { parts }, status: 200 })
  jest.mocked(axios.put).mockImplementation(async (_url, data) => {
    const chunks: Buffer[] = []
    for await (const chunk of data as ReadStream) chunks.push(chunk as Buffer)
    bodies.push(Buffer.concat(chunks))
    return { status: 200, headers: { etag: `"etag-${bodies.length}"` } }
  })
})

afterEach(() => {
  rmSync(directory, { recursive: true, force: true })
  jest.restoreAllMocks()
})

test('streams exact server ranges and finalizes with unchanged ETags, without Portal cookies on PUT', async () => {
  await uploadVersionFile(zip, version, 'portal-cookie', 2)
  expect(bodies.map(body => body.toString())).toEqual(['012', '3456789'])
  expect(axios.post).toHaveBeenNthCalledWith(
    1,
    'https://portal-api.cfx.re/v1/assets/7/versions/102/upload',
    { size: 10 },
    { headers: { Cookie: 'portal-cookie' } }
  )
  expect(axios.put).toHaveBeenNthCalledWith(
    1,
    parts[0].url,
    expect.any(ReadStream),
    {
      headers: {
        'Content-Type': 'application/octet-stream',
        'Content-Length': 3
      },
      maxBodyLength: Infinity,
      maxRedirects: 0
    }
  )
  expect(axios.post).toHaveBeenLastCalledWith(
    'https://portal-api.cfx.re/v1/assets/7/versions/102/upload/finalize',
    {
      uploaded_parts: [
        { part_number: 1, etag: '"etag-1"' },
        { part_number: 2, etag: '"etag-2"' }
      ]
    },
    { headers: { Cookie: 'portal-cookie' } }
  )
})

test.each([
  { plan: [] },
  { plan: [parts[0]] },
  { plan: [{ ...parts[0], byte_range_start: 1 }, parts[1]] },
  { plan: [parts[0], { ...parts[1], byte_range_end: 11 }] },
  { plan: [parts[0], { ...parts[1], part_number: 1 }] },
  { plan: [{ ...parts[0], url: 'http://storage.invalid/one' }, parts[1]] }
])(
  'rejects invalid upload plans before sending bytes: %j',
  async ({ plan }) => {
    jest.mocked(axios.post).mockResolvedValue({ data: { parts: plan } })
    await expect(
      uploadVersionFile(zip, version, 'portal-cookie', 2)
    ).rejects.toThrow()
    expect(axios.put).not.toHaveBeenCalled()
    expect(axios.post).toHaveBeenCalledTimes(1)
  }
)

test('does not finalize a part without an ETag', async () => {
  jest.mocked(axios.put).mockResolvedValue({ status: 200, headers: {} })
  await expect(
    uploadVersionFile(zip, version, 'portal-cookie', 2)
  ).rejects.toThrow('Failed to upload Portal part 1')
  expect(axios.post).toHaveBeenCalledTimes(1)
})

test('stops after a failed PUT and does not expose its signed URL', async () => {
  jest.mocked(axios.put).mockRejectedValue(new Error(parts[0].url))
  await expect(
    uploadVersionFile(zip, version, 'portal-cookie', 2)
  ).rejects.toThrow('Failed to upload Portal part 1')
  expect(axios.put).toHaveBeenCalledTimes(1)
  expect(axios.post).toHaveBeenCalledTimes(1)
  expect(JSON.stringify(jest.mocked(core.error).mock.calls)).not.toContain(
    'signature=secret'
  )
})
