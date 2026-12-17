import type { ComponentProps } from 'react'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import WardrobePage from '@/app/dashboard/wardrobe/page'

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}))

const listed = vi.hoisted(() => ({
  items: [] as Array<Record<string, unknown>>,
  memberId: undefined as string | undefined,
  useItems: vi.fn(),
}))

vi.mock('@/lib/hooks/use-family', () => ({
  useFamilyBrowse: () => ({ familyMemberId: listed.memberId }),
}))

vi.mock('@/lib/hooks/use-items', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/hooks/use-items')>()
  const query = { data: undefined, isLoading: false, error: null }
  const mutation = { mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false }
  return {
    ...actual,
    useItems: (...args: unknown[]) => {
      listed.useItems(...args)
      return { ...query, data: { items: listed.items, total: listed.items.length } }
    },
    useItem: () => query,
    useItemTypes: () => query,
    useTaggingProgress: () => query,
    usePhotoJobRefresh: () => undefined,
    useReanalyzeItem: () => mutation,
    useCancelAnalysis: () => mutation,
    useBulkDeleteItems: () => mutation,
    useBulkReanalyzeItems: () => mutation,
    useBulkCancelAnalysis: () => mutation,
    useBulkRotateItems: () => mutation,
    useBulkRemoveBackgroundItems: () => mutation,
    useRemoveBackground: () => mutation,
  }
})

vi.mock('@/lib/hooks/use-user', () => ({ useUserTimezone: () => 'UTC' }))
vi.mock('@/lib/hooks/use-features', () => ({ useAiUiEnabled: () => true }))
vi.mock('@/lib/hooks/use-preferences', () => ({ usePreferences: () => ({ data: undefined }) }))

vi.mock('@/lib/hooks/use-translated-constants', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/hooks/use-translated-constants')>()),
  useClothingTypes: () => [],
  useClothingColors: () => [],
  useSubtypeLabel: () => (value: string) => value,
  useTypeLabel: () => (value: string) => value,
}))

vi.mock('@/components/add-item-dialog', () => ({ AddItemDialog: () => null }))
vi.mock('@/components/analysis-queue-panel', () => ({ AnalysisQueuePanel: () => null }))
vi.mock('@/components/item-usage', () => ({ SharedItemUsage: () => null }))
vi.mock('@/components/item-detail-dialog', async (importOriginal) => {
  const { ItemDetailDialog } = await importOriginal<typeof import('@/components/item-detail-dialog')>()
  return {
    ItemDetailDialog: (props: ComponentProps<typeof ItemDetailDialog>) =>
      props.familyMemberId ? <ItemDetailDialog {...props} /> : null,
  }
})
vi.mock('@/components/bulk-action-toolbar', () => ({ BulkActionToolbar: () => null }))
vi.mock('@/components/export-dialog', () => ({ ExportDialog: () => null }))

describe('WardrobePage add buttons', () => {
  it('names both the phone and desktop add buttons', () => {
    render(<WardrobePage />)

    expect(screen.getAllByRole('button', { name: 'actions.addItem' })).toHaveLength(2)
    expect(screen.queryByRole('combobox', { name: 'viewer' })).not.toBeInTheDocument()
  })
})

describe('WardrobePage item card', () => {
  afterEach(() => {
    listed.items = []
  })

  it('shows the whole photo instead of cropping a tall garment', () => {
    listed.items = [
      {
        id: 'i1',
        type: 'dress',
        name: 'Maxi dress',
        status: 'ready',
        processing_kind: null,
        favorite: false,
        needs_wash: false,
        primary_color: 'red',
        colors: ['red'],
        tags: {},
        wear_count: 0,
        last_worn_at: null,
        thumbnail_url: '/dress-thumb.jpg',
        image_url: '/dress.jpg',
        updated_at: '2026-12-01T00:00:00Z',
      },
    ]
    render(<WardrobePage />)

    const photo = screen.getByAltText('Maxi dress')
    expect(photo).toHaveClass('object-contain')
    expect(photo).not.toHaveClass('object-cover')
  })
})

describe('family wardrobe', () => {
  afterEach(() => {
    listed.items = []
    listed.memberId = undefined
  })

  it('scopes the item list and opens a photo preview without owner controls', () => {
    listed.memberId = 'family-member'
    listed.items = [{
      id: 'shared-item',
      type: 'shirt',
      name: 'Shared shirt',
      status: 'ready',
      tags: {},
      colors: ['blue'],
      additional_images: [],
      image_url: '/shared-shirt.jpg',
    }]

    render(<WardrobePage />)

    expect(listed.useItems).toHaveBeenLastCalledWith(expect.anything(), 1, expect.any(Number), 'family-member')
    expect(screen.getByRole('heading', { name: 'wardrobe', level: 1 })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'actions.addItem' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'actions.export' })).not.toBeInTheDocument()
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Shared shirt/ }))
    const dialog = screen.getByRole('dialog', { name: 'Shared shirt' })
    expect(within(dialog).getByAltText('Shared shirt')).toBeInTheDocument()
  })
})
