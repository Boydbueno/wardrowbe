'use client';

import { useState } from 'react';
import Image from 'next/image';
import { useFormatter, useTranslations } from 'next-intl';
import { SharedItemUsage } from '@/components/item-usage';
import { OutfitPreviewDialog } from '@/components/outfit-preview-dialog';
import { Badge } from '@/components/ui/badge';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import {
  useColorLabel,
  useFitLabel,
  useFormalityLabel,
  useMaterialLabel,
  usePatternLabel,
  useSeasonLabel,
  useStyleLabel,
  useSubtypeLabel,
  useTypeLabel,
} from '@/lib/hooks/use-translated-constants';
import type { Item, Outfit } from '@/lib/types';

export function SharedItemPreview({ item, familyMemberId, onClose }: {
  item: Item;
  familyMemberId: string;
  onClose: () => void;
}) {
  const [outfit, setOutfit] = useState<Outfit | null>(null);
  const typeLabel = useTypeLabel();
  const subtypeLabel = useSubtypeLabel();
  const title = item.name || typeLabel(item.type);
  const primaryImage = item.medium_url || item.image_url || item.thumbnail_url;
  const photos = [
    ...(primaryImage ? [{ id: item.id, src: primaryImage }] : []),
    ...item.additional_images.flatMap((image) => {
      const src = image.medium_url || image.image_url || image.thumbnail_url;
      return src ? [{ id: image.id, src }] : [];
    }),
  ];

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>
            {[typeLabel(item.type), item.subtype && subtypeLabel(item.subtype), item.brand].filter(Boolean).join(' · ')}
          </DialogDescription>
        </DialogHeader>
        {photos.map(({ id, src }) => (
          <div key={id} className="relative aspect-square rounded-md bg-muted">
            <Image src={src} alt={title} fill className="object-contain" sizes="(max-width: 640px) 90vw, 460px" />
          </div>
        ))}
        <GarmentDetails item={item} />
        {item.notes && <p className="whitespace-pre-wrap break-words text-sm">{item.notes}</p>}
        <SharedItemUsage itemId={item.id} familyMemberId={familyMemberId} onOutfitSelect={setOutfit} />
        {outfit && <OutfitPreviewDialog outfit={outfit} open onClose={() => setOutfit(null)} readOnly />}
      </DialogContent>
    </Dialog>
  );
}

function GarmentDetails({ item }: { item: Item }) {
  const t = useTranslations('family.browsing');
  const tt = useTranslations('wardrobe.itemDetail.tagsEditor');
  const format = useFormatter();
  const colorLabel = useColorLabel();
  const fitLabel = useFitLabel();
  const formalityLabel = useFormalityLabel();
  const materialLabel = useMaterialLabel();
  const patternLabel = usePatternLabel();
  const seasonLabel = useSeasonLabel();
  const styleLabel = useStyleLabel();
  const { tags } = item;
  const colors = item.colors.length ? item.colors : tags?.colors ?? [];
  const material = tags?.material ?? item.material;
  const pattern = tags?.pattern ?? item.pattern;
  const formality = tags?.formality ?? item.formality;
  const details = [
    { label: t('size'), value: tags?.size?.trim() },
    { label: tt('fit'), value: tags?.fit && fitLabel(tags.fit) },
    { label: tt('material'), value: material && materialLabel(material) },
    { label: tt('pattern'), value: pattern && patternLabel(pattern) },
    { label: tt('style'), value: format.list((tags?.style ?? item.style ?? []).map(styleLabel)) },
    { label: tt('season'), value: format.list((tags?.season ?? item.season ?? []).map(seasonLabel)) },
    { label: tt('formality'), value: formality && formalityLabel(formality) },
    { label: t('careInstructions'), value: tags?.care_instructions?.trim() },
  ].filter(({ value }) => value);

  if (colors.length === 0 && details.length === 0) return null;

  return (
    <section className="space-y-2 border-t pt-2">
      <h3 className="text-sm font-medium">{t('garmentDetails')}</h3>
      {colors.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {colors.map((color) => <Badge key={color} variant="outline">{colorLabel(color)}</Badge>)}
        </div>
      )}
      {details.length > 0 && (
        <dl className="grid gap-x-4 gap-y-2 text-sm sm:grid-cols-2">
          {details.map(({ label, value }) => (
            <div key={label}>
              <dt className="text-xs text-muted-foreground">{label}</dt>
              <dd className="whitespace-pre-wrap break-words">{value}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}
