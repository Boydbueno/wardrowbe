'use client';

import { useTranslations } from 'next-intl';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import type { useFamilyBrowse } from '@/lib/hooks/use-family';

const OWN_VIEW = 'self';

export function FamilyMemberPicker({
  familyMembers,
  familyMemberId,
  selectFamilyMember,
}: ReturnType<typeof useFamilyBrowse>) {
  const t = useTranslations('family.browsing');
  if (!familyMembers?.length) return null;

  return (
    <Select
      value={familyMemberId ?? OWN_VIEW}
      onValueChange={(value) => selectFamilyMember(value === OWN_VIEW ? undefined : value)}
    >
      <SelectTrigger aria-label={t('viewer')} className="w-full sm:w-48">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={OWN_VIEW}>{t('mine')}</SelectItem>
        {familyMembers.map((member) => (
          <SelectItem key={member.id} value={member.id}>{member.display_name}</SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
