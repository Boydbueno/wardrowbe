'use client';

import type { ReactNode } from 'react';
import Image from 'next/image';
import { ChevronLeft, ChevronRight, X } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { Item, ItemImage } from '@/lib/types';
import { cn } from '@/lib/utils';

interface ItemDetailLayoutProps {
  title: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  gallery: ReactNode;
  children: ReactNode;
  actions?: ReactNode;
  footer?: ReactNode;
}

export function ItemDetailLayout({
  title, open, onOpenChange, gallery, children, actions, footer,
}: ItemDetailLayoutProps) {
  const tc = useTranslations('common');

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        aria-describedby={undefined}
        className="sm:max-w-2xl max-h-[90vh] flex flex-col p-0 overflow-hidden [&>button]:hidden"
      >
        <DialogHeader className="flex flex-row items-center gap-2 space-y-0 p-4 border-b flex-shrink-0">
          <DialogTitle className={cn(
            'text-xl min-w-0 truncate',
            actions ? 'max-w-[45%] sm:max-w-none sm:flex-1' : 'flex-1',
          )}>
            {title}
          </DialogTitle>
          {actions && (
            // Let the toolbar scroll on narrow screens so the close button stays reachable.
            <div className="flex-1 min-w-0 overflow-x-auto overscroll-x-contain [scrollbar-width:none] [&::-webkit-scrollbar]:hidden sm:flex-none">
              <div className="flex w-max ml-auto items-center gap-1">{actions}</div>
            </div>
          )}
          <Button
            variant="ghost"
            size="icon"
            onClick={() => onOpenChange(false)}
            className="rounded-full flex-shrink-0"
            title={tc('close')}
            aria-label={tc('close')}
          >
            <X className="h-5 w-5" />
          </Button>
        </DialogHeader>
        <div className="flex-1 overflow-y-auto overscroll-contain p-6 pt-4">
          <div className="grid gap-6 sm:grid-cols-2 [&>*]:min-w-0">
            {gallery}
            <div className="space-y-4">{children}</div>
          </div>
          {footer}
        </div>
      </DialogContent>
    </Dialog>
  );
}

interface GalleryPhoto {
  id: string;
  url: string;
  thumbnailUrl: string;
  attachment?: ItemImage;
}

interface ItemPhotoGalleryProps {
  item: Item;
  primaryImageUrl?: string;
  selectedIndex: number;
  onSelect: (index: number) => void;
  overlay?: ReactNode;
  photoActions?: (image: ItemImage, index: number) => ReactNode;
  addPhoto?: ReactNode;
}

export function ItemPhotoGallery({
  item, primaryImageUrl, selectedIndex, onSelect, overlay, photoActions, addPhoto,
}: ItemPhotoGalleryProps) {
  const t = useTranslations('wardrobe.itemDetail');
  const typeLabel = useTypeLabel();
  const photos: GalleryPhoto[] = [
    ...(primaryImageUrl ? [{ id: 'primary', url: primaryImageUrl, thumbnailUrl: primaryImageUrl }] : []),
    ...(item.additional_images ?? []).flatMap((image) => {
      const url = image.image_url || image.medium_url || image.thumbnail_url;
      return url
        ? [{ id: image.id, url, thumbnailUrl: image.thumbnail_url || url, attachment: image }]
        : [];
    }),
  ];
  const currentIndex = photos[selectedIndex] ? selectedIndex : 0;
  const current = photos[currentIndex];

  return (
    <div className="space-y-2">
      <div className="relative aspect-square bg-muted rounded-lg overflow-hidden">
        {current && (
          <Image
            key={current.id}
            src={current.url}
            alt={item.name || typeLabel(item.type)}
            fill
            className="object-contain"
            sizes="(max-width: 640px) 100vw, 50vw"
          />
        )}
        {photos.length > 1 && (
          <>
            <button
              type="button"
              className="absolute left-1 top-1/2 -translate-y-1/2 bg-black/50 text-white rounded-full p-1 hover:bg-black/70"
              onClick={() => onSelect((currentIndex - 1 + photos.length) % photos.length)}
              aria-label={t('titles.previousImage')}
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
            <button
              type="button"
              className="absolute right-1 top-1/2 -translate-y-1/2 bg-black/50 text-white rounded-full p-1 hover:bg-black/70"
              onClick={() => onSelect((currentIndex + 1) % photos.length)}
              aria-label={t('titles.nextImage')}
            >
              <ChevronRight className="h-4 w-4" />
            </button>
            <div className="absolute bottom-2 left-1/2 -translate-x-1/2 flex gap-1 rounded-full bg-black/40 px-1.5 py-1">
              {photos.map((photo, index) => (
                <button
                  key={photo.id}
                  type="button"
                  aria-label={t('titles.showImage', { current: index + 1, total: photos.length })}
                  aria-pressed={index === currentIndex}
                  className={cn('w-1.5 h-1.5 rounded-full', index === currentIndex ? 'bg-white' : 'bg-white/50')}
                  onClick={() => onSelect(index)}
                />
              ))}
            </div>
          </>
        )}
        {overlay}
      </div>
      {(photos.length > 1 || photoActions || addPhoto) && (
        <div className="flex gap-1.5 overflow-x-auto">
          {photos.map((photo, index) => (
            <div key={photo.id} className="relative flex-shrink-0">
              <button
                type="button"
                aria-label={t('titles.showImage', { current: index + 1, total: photos.length })}
                aria-pressed={index === currentIndex}
                className={cn(
                  'relative w-12 h-12 rounded border-2 overflow-hidden',
                  index === currentIndex ? 'border-primary' : 'border-transparent',
                )}
                onClick={() => onSelect(index)}
              >
                <Image
                  src={photo.thumbnailUrl}
                  alt={photo.attachment ? '' : t('view.primaryImage')}
                  fill
                  className="object-cover"
                  sizes="48px"
                />
              </button>
              {photo.attachment && photoActions?.(photo.attachment, index)}
            </div>
          ))}
          {addPhoto}
        </div>
      )}
    </div>
  );
}
