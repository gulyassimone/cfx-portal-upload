import axios from 'axios'
import { createReadStream, statSync } from 'fs'
import { finished } from 'stream/promises'
import * as core from '@actions/core'
import { logPortalRequest } from './portal-log'
import { UploadedVersion, Urls } from './types'

interface UploadPart {
  part_number: number
  byte_range_start: number
  byte_range_end: number
  url: string
}

/** Portal ranges use an exclusive end, like the browser File.slice API. */
export async function uploadVersionFile(
  zipPath: string,
  uploaded: UploadedVersion,
  cookies: string,
  readBufferSize: number
): Promise<void> {
  const size = statSync(zipPath).size
  if (!size || !Number.isSafeInteger(readBufferSize) || readBufferSize <= 0)
    throw new Error('Asset ZIP must be nonempty and chunkSize positive')
  const versionPath = `assets/${uploaded.assetId}/versions/${uploaded.versionId}`
  const response = await logPortalRequest(
    `POST /${versionPath}/upload (bytes=${size})`,
    async () =>
      axios.post<{ parts: UploadPart[] }>(
        `${Urls.API}${versionPath}/upload`,
        { size },
        { headers: { Cookie: cookies } }
      ),
    [cookies]
  )
  const parts = response.data?.parts
  if (!Array.isArray(parts) || !parts.length)
    throw new Error('Portal did not return upload parts')
  let offset = 0
  const numbers = new Set<number>()
  for (const part of parts) {
    if (
      !part ||
      !Number.isSafeInteger(part.part_number) ||
      part.part_number <= 0 ||
      numbers.has(part.part_number) ||
      !Number.isSafeInteger(part.byte_range_start) ||
      !Number.isSafeInteger(part.byte_range_end) ||
      part.byte_range_start !== offset ||
      part.byte_range_end <= offset ||
      part.byte_range_end > size ||
      typeof part.url !== 'string'
    )
      throw new Error('Portal returned invalid upload parts')
    let url: URL
    try {
      url = new URL(part.url)
    } catch {
      throw new Error('Portal returned an invalid upload URL')
    }
    if (url.protocol !== 'https:' || url.username || url.password)
      throw new Error('Portal returned an invalid upload URL')
    numbers.add(part.part_number)
    offset = part.byte_range_end
  }
  if (offset !== size)
    throw new Error('Portal upload parts do not cover the complete ZIP')

  const uploadedParts: { part_number: number; etag: string }[] = []
  for (const part of parts) {
    const stream = createReadStream(zipPath, {
      start: part.byte_range_start,
      end: part.byte_range_end - 1,
      highWaterMark: readBufferSize
    })
    try {
      const result = await logPortalRequest(
        `PUT upload part ${part.part_number} (bytes=${part.byte_range_end - part.byte_range_start})`,
        async () =>
          axios.put(part.url, stream, {
            headers: {
              'Content-Type': 'application/octet-stream',
              'Content-Length': part.byte_range_end - part.byte_range_start
            },
            maxBodyLength: Infinity,
            maxRedirects: 0
          }),
        [cookies, part.url]
      )
      const etag: unknown = result.headers?.etag
      if (typeof etag !== 'string' || !etag.trim())
        throw new Error('Storage did not return an ETag')
      uploadedParts.push({ part_number: part.part_number, etag })
    } catch {
      // Axios errors can include the signed storage URL. Keep it out of callers' logs.
      throw new Error(`Failed to upload Portal part ${part.part_number}`)
    } finally {
      stream.destroy()
      await finished(stream).catch(() => {})
    }
    core.info(`Uploaded part ${uploadedParts.length}/${parts.length}`)
  }
  await logPortalRequest(
    `POST /${versionPath}/upload/finalize`,
    async () =>
      axios.post(
        `${Urls.API}${versionPath}/upload/finalize`,
        { uploaded_parts: uploadedParts },
        { headers: { Cookie: cookies } }
      ),
    [cookies]
  )
  core.info('Upload completed.')
}
