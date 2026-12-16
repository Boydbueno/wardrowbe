'use client';

import Image from 'next/image';
import { Badge } from '@/components/ui/badge';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { useSubtypeLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { Item } from '@/lib/types';

export function SharedItemPreview({ item, onClose }: { item: Item; onClose: () => void }) {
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
        {item.colors.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {item.colors.map((color) => <Badge key={color} variant="outline">{color}</Badge>)}
          </div>
        )}
        {item.notes && <p className="whitespace-pre-wrap break-words text-sm">{item.notes}</p>}
      </DialogContent>
    </Dialog>
  );
}
