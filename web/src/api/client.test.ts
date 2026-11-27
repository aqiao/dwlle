import { describe, expect, it, vi } from 'vitest'
import { jsonResponse } from '../test/setup'
import { executeQuery, getRun, listDataAssets, putDataAssetBinding } from './client'

describe('typed API client', () => {
  it('adds bearer authentication and Workspace query parameters', async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse([]))

    await listDataAssets(7)

    expect(fetch).toHaveBeenCalledWith('/api/v1/dataassets?workspace_id=7', {
      method: 'GET',
      headers: { Authorization: 'Bearer test-access-token' },
      body: undefined,
    })
  })

  it('serializes binding references as JSON without adding credential fields', async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ environment: 'test' }))

    await putDataAssetBinding(3, 'test', {
      secret_ref: 'dwlle/test/orders',
      catalog: 'iceberg',
      database_name: 'curated',
      table_name: 'orders',
    })

    expect(fetch).toHaveBeenCalledWith('/api/v1/dataassets/3/bindings/test', {
      method: 'PUT',
      headers: {
        Authorization: 'Bearer test-access-token',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        secret_ref: 'dwlle/test/orders',
        catalog: 'iceberg',
        database_name: 'curated',
        table_name: 'orders',
      }),
    })
  })

  it('preserves backend validation messages and HTTP status', async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ detail: [{ msg: 'SQL must be SELECT' }] }, 422))

    await expect(executeQuery({ workspace_id: 1, environment: 'development', sql: 'DELETE FROM orders', max_rows: 100 })).rejects.toMatchObject({
      name: 'ApiError',
      status: 422,
      message: 'SQL must be SELECT',
    })
  })

  it('reads unified errors and emits the existing unauthorized event', async () => {
    vi.mocked(fetch).mockResolvedValue(jsonResponse({ error: { code: 'session_expired', message: '登录已过期' } }, 401))
    const unauthorized = vi.fn()
    window.addEventListener('dwlle:unauthorized', unauthorized)

    await expect(getRun(8)).rejects.toMatchObject({ status: 401, code: 'session_expired', message: '登录已过期' })
    expect(unauthorized).toHaveBeenCalledOnce()
    window.removeEventListener('dwlle:unauthorized', unauthorized)
  })
})
