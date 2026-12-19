'use client';

import { useQuery, useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api, ApiError } from '@/lib/api';
import { useSetTokenIfAvailable, applySessionToken } from '@/lib/hooks/use-session-token';
import { useUserProfile, type UserProfile } from '@/lib/hooks/use-user';
import { Family, FamilyCreateResponse, JoinFamilyResponse, FamilyMember } from '@/lib/types';
import { queryKeys } from '@/lib/hooks/query-keys';

export function useFamily() {
  const { status } = useSession();
  const queryClient = useQueryClient();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.family,
    queryFn: () => {
      // A user without a family gets a 404 here, which the browser logs as a
      // failed request on every page. When the loaded profile already says the
      // user has no family, skip the request. A profile that was invalidated
      // (a membership change below) is not trusted, so joining still fetches.
      const profileState = queryClient.getQueryState<UserProfile>(queryKeys.userProfile);
      const profile = profileState?.data;
      if (profile && !profileState.isInvalidated && !profile.family_id) {
        return Promise.resolve(null);
      }
      return api.get<Family>('/families/me').catch((error) => {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      });
    },
    enabled: status !== 'loading',
  });
}

// Joining, creating or leaving a family changes the profile's family_id, which
// useFamily reads to decide whether to ask for the family at all, so the
// profile is refreshed before the family itself.
async function refreshMembership(queryClient: QueryClient) {
  await queryClient.invalidateQueries({ queryKey: queryKeys.userProfile });
  await queryClient.invalidateQueries({ queryKey: queryKeys.family });
}

// Matched by user id because a member's email can change under them, for example when a
// verified sign-in reclaims it and parks this account on a placeholder address.
export function useCurrentFamilyMember(family: Family | null | undefined): {
  member: FamilyMember | undefined;
  isPending: boolean;
  isError: boolean;
} {
  const { data: profile, isPending, isError } = useUserProfile();
  return { member: family?.members.find((m) => m.id === profile?.id), isPending, isError };
}

export function useCreateFamily() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: async (name: string) => {
      applySessionToken(session);
      return api.post<FamilyCreateResponse>('/families', { name });
    },
    onSuccess: () => refreshMembership(queryClient),
  });
}

export function useUpdateFamily() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: async (name: string) => {
      applySessionToken(session);
      return api.patch<Family>('/families/me', { name });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.family });
    },
  });
}

export function useJoinFamily() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: async (inviteCode: string) => {
      applySessionToken(session);
      return api.post<JoinFamilyResponse>('/families/join', { invite_code: inviteCode });
    },
    onSuccess: () => refreshMembership(queryClient),
  });
}

export function useJoinFamilyByToken() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (token: string) => {
      applySessionToken(session);
      return api.post<JoinFamilyResponse>('/families/join-by-token', { token });
    },
    onSuccess: () => refreshMembership(queryClient),
  });
}

export function useLeaveFamily() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async () => {
      applySessionToken(session);
      return api.post<{ message: string }>('/families/me/leave');
    },
    onSuccess: () => refreshMembership(queryClient),
  });
}

export function useRegenerateInviteCode() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: async () => {
      applySessionToken(session);
      return api.post<{ invite_code: string }>('/families/me/regenerate-code');
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.family });
    },
  });
}

export function useInviteMember() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: async ({ email, role }: { email: string; role?: string }) => {
      applySessionToken(session);
      return api.post<{ id: string; email: string; expires_at: string; email_sent: boolean }>(
        '/families/me/invite',
        { email, role: role || 'member' }
      );
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.family });
    },
  });
}

export function useCancelInvite() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (inviteId: string) => {
      applySessionToken(session);
      return api.delete(`/families/me/invites/${inviteId}`);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.family });
    },
  });
}

export function useUpdateMemberRole() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async ({ memberId, role }: { memberId: string; role: string }) => {
      applySessionToken(session);
      return api.patch<FamilyMember>(`/families/me/members/${memberId}`, { role });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.family });
    },
  });
}

export function useRemoveMember() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (memberId: string) => {
      applySessionToken(session);
      return api.delete(`/families/me/members/${memberId}`);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.family });
    },
  });
}
