import type { ComponentType } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import FamilyPage from '@/app/dashboard/family/page'
import FamilyFeedPage from '@/app/dashboard/family/feed/page'
import { toast } from 'sonner'
import { useCurrentFamilyMember, useFamily, useInviteMember, useUpdateFamily } from '@/lib/hooks/use-family'
import { useFamilyOutfits } from '@/lib/hooks/use-outfits'
import { useUserProfile } from '@/lib/hooks/use-user'
import type { Family } from '@/lib/types'

const { replaceRoute } = vi.hoisted(() => ({ replaceRoute: vi.fn() }))

vi.mock('next/navigation', () => ({ useRouter: () => ({ replace: replaceRoute }) }))
vi.mock('@/lib/hooks/use-user', () => ({ useUserProfile: vi.fn() }))
vi.mock('@/lib/hooks/use-family', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/hooks/use-family')>()),
  useFamily: vi.fn(),
  useInviteMember: vi.fn(),
  useUpdateFamily: vi.fn(),
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), warning: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/hooks/use-outfits', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/hooks/use-outfits')>()),
  useFamilyOutfits: vi.fn(),
}))

const family: Family = {
  id: 'family',
  name: 'Household',
  family_feed_enabled: true,
  family_browsing_enabled: false,
  invite_code: 'code',
  pending_invites: [],
  created_at: '2026-01-01T00:00:00Z',
  members: [
    {
      id: 'detached-admin',
      display_name: 'Admin Person',
      email: 'detached-admin@detached.invalid',
      role: 'admin',
      created_at: '2026-01-01T00:00:00Z',
    },
    {
      id: 'member',
      display_name: 'Member Person',
      email: 'member@example.com',
      role: 'member',
      created_at: '2026-01-01T00:00:00Z',
    },
  ],
}

const profileLoading = { data: undefined, isPending: true, isError: false }
const profileFailed = { data: undefined, isPending: false, isError: true }
const profileOfAdmin = { data: { id: 'detached-admin' }, isPending: false, isError: false }

function mockProfile(profile: typeof profileLoading | typeof profileOfAdmin) {
  vi.mocked(useUserProfile).mockReturnValue(
    profile as unknown as ReturnType<typeof useUserProfile>
  )
}

function renderPage(Page: ComponentType) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Page />
    </QueryClientProvider>
  )
}

function mockFamily(value: Family) {
  vi.mocked(useFamily).mockReturnValue({
    data: value,
    isLoading: false,
    isError: false,
  } as unknown as ReturnType<typeof useFamily>)
}

beforeEach(() => {
  vi.clearAllMocks()
  mockFamily(family)
  vi.mocked(useUpdateFamily).mockReturnValue({
    mutateAsync: vi.fn().mockResolvedValue(family),
    isPending: false,
  } as unknown as ReturnType<typeof useUpdateFamily>)
  vi.mocked(useFamilyOutfits).mockReturnValue({
    data: undefined,
    isLoading: false,
  } as unknown as ReturnType<typeof useFamilyOutfits>)
  vi.mocked(useInviteMember).mockReturnValue({
    mutateAsync: vi.fn(),
    isPending: false,
  } as unknown as ReturnType<typeof useInviteMember>)
})

describe('useCurrentFamilyMember', () => {
  it.each([
    [
      'a detached admin by user id',
      family,
      profileOfAdmin,
      { memberId: 'detached-admin', isPending: false, isError: false },
    ],
    [
      'nobody while the profile loads',
      family,
      profileLoading,
      { memberId: undefined, isPending: true, isError: false },
    ],
    [
      'nobody when the profile fails',
      family,
      profileFailed,
      { memberId: undefined, isPending: false, isError: true },
    ],
    [
      'nobody while the family loads',
      undefined,
      profileOfAdmin,
      { memberId: undefined, isPending: false, isError: false },
    ],
  ])('finds %s', (_case, loadedFamily, profile, expected) => {
    mockProfile(profile)

    const { result } = renderHook(() => useCurrentFamilyMember(loadedFamily))

    expect({
      memberId: result.current.member?.id,
      isPending: result.current.isPending,
      isError: result.current.isError,
    }).toEqual(expected)
  })
})

describe('pages that depend on the current member', () => {
  it.each([
    ['while the profile loads', profileLoading, [], ['Admin', 'Member', 'pageLoad.title'], undefined],
    ['when the profile fails', profileFailed, ['pageLoad.title'], ['Admin', 'Member'], undefined],
    ['once the profile loads', profileOfAdmin, ['Member'], ['Admin', 'pageLoad.title'], 'member'],
  ])(
    'the feed never offers the user their own outfits %s',
    (_case, profile, shown, hidden, activeMemberId) => {
      mockProfile(profile)

      renderPage(FamilyFeedPage)

      for (const text of shown) expect(screen.getByText(text)).toBeInTheDocument()
      for (const text of hidden) expect(screen.queryByText(text)).not.toBeInTheDocument()
      expect(useFamilyOutfits).not.toHaveBeenCalledWith('detached-admin')
      expect(useFamilyOutfits).toHaveBeenLastCalledWith(activeMemberId)
    }
  )

  it.each([
    ['while the profile loads', profileLoading, [], ['Household', 'sendInviteDesc', 'pageLoad.title']],
    ['when the profile fails', profileFailed, ['pageLoad.title'], ['Household', 'sendInviteDesc']],
    ['once the profile loads', profileOfAdmin, ['Household', 'sendInviteDesc'], ['pageLoad.title']],
  ])('the family page decides admin controls only %s', (_case, profile, shown, hidden) => {
    mockProfile(profile)

    renderPage(FamilyPage)

    for (const text of shown) expect(screen.getByText(text)).toBeInTheDocument()
    for (const text of hidden) expect(screen.queryByText(text)).not.toBeInTheDocument()
  })
})

describe('inviting a member', () => {
  it.each([
    ['confirms an emailed invite', true, 'success', 'toasts.inviteSent'],
    ['warns when the email did not go out', false, 'warning', 'toasts.inviteNotEmailed'],
  ] as const)('%s', async (_case, emailSent, level, message) => {
    mockProfile(profileOfAdmin)
    const mutateAsync = vi.mocked(useInviteMember().mutateAsync)
    mutateAsync.mockResolvedValue({
      id: 'invite',
      email: 'guest@example.com',
      expires_at: '2026-01-08T00:00:00Z',
      email_sent: emailSent,
    })
    renderPage(FamilyPage)

    fireEvent.change(screen.getByPlaceholderText('inviteEmailPlaceholder'), {
      target: { value: 'guest@example.com' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'sendInvite' }))

    await waitFor(() => expect(toast[level]).toHaveBeenCalledWith(message))
    expect(mutateAsync).toHaveBeenCalledWith({ email: 'guest@example.com', role: 'member' })
  })
})

describe('family feed setting', () => {
  it('lets an admin change the setting beside the feed link', () => {
    mockProfile(profileOfAdmin)
    renderPage(FamilyPage)

    const toggle = screen.getByRole('switch', { name: 'familyOutfits.enableFeed' })
    expect(toggle).toBeChecked()
    expect(screen.getByRole('link', { name: 'familyOutfits.openFeed' })).toBeInTheDocument()

    fireEvent.click(toggle)

    expect(useUpdateFamily().mutateAsync).toHaveBeenCalledWith({ family_feed_enabled: false })
  })

  it('keeps the switch available to admins when the feed is off', () => {
    mockProfile(profileOfAdmin)
    mockFamily({ ...family, family_feed_enabled: false })
    renderPage(FamilyPage)

    const toggle = screen.getByRole('switch', { name: 'familyOutfits.enableFeed' })
    expect(toggle).not.toBeChecked()
    expect(screen.queryByRole('link', { name: 'familyOutfits.openFeed' })).not.toBeInTheDocument()

    fireEvent.click(toggle)

    expect(useUpdateFamily().mutateAsync).toHaveBeenCalledWith({ family_feed_enabled: true })
  })

  it('reports a failed update and keeps the saved setting', async () => {
    mockProfile(profileOfAdmin)
    vi.mocked(useUpdateFamily().mutateAsync).mockRejectedValueOnce(new Error())
    renderPage(FamilyPage)

    const toggle = screen.getByRole('switch', { name: 'familyOutfits.enableFeed' })
    fireEvent.click(toggle)

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('default'))
    expect(toggle).toBeChecked()
  })

  it.each([true, false])('hides the admin switch from members when the feed is %s', (enabled) => {
    mockProfile({ ...profileOfAdmin, data: { id: 'member' } })
    mockFamily({ ...family, family_feed_enabled: enabled })
    renderPage(FamilyPage)

    expect(screen.queryByRole('switch', { name: 'familyOutfits.enableFeed' })).not.toBeInTheDocument()
    expect(!!screen.queryByRole('link', { name: 'familyOutfits.openFeed' })).toBe(enabled)
  })

  it('redirects a direct visit without requesting family outfits when the feed is off', () => {
    mockProfile(profileOfAdmin)
    mockFamily({ ...family, family_feed_enabled: false })
    renderPage(FamilyFeedPage)

    expect(replaceRoute).toHaveBeenCalledWith('/dashboard/family')
    expect(useFamilyOutfits).toHaveBeenLastCalledWith(undefined)
    expect(screen.queryByText('feed.title')).not.toBeInTheDocument()
  })
})

describe('family browsing setting', () => {
  it('lets an admin enable browsing while the feed is off', () => {
    mockProfile(profileOfAdmin)
    mockFamily({ ...family, family_feed_enabled: false })
    renderPage(FamilyPage)

    const toggle = screen.getByRole('switch', { name: 'browsing.enable' })
    expect(toggle).not.toBeChecked()
    fireEvent.click(toggle)

    expect(useUpdateFamily().mutateAsync).toHaveBeenCalledWith({ family_browsing_enabled: true })
  })

  it('hides the browsing switch from other members', () => {
    mockProfile({ ...profileOfAdmin, data: { id: 'member' } })
    renderPage(FamilyPage)

    expect(screen.queryByRole('switch', { name: 'browsing.enable' })).not.toBeInTheDocument()
  })
})
