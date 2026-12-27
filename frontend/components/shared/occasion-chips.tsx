'use client';

import React from 'react';
import {
  Briefcase,
  Dumbbell,
  GlassWater,
  Heart,
  Shirt,
  Tag,
  TreePine,
} from 'lucide-react';

import { cn } from '@/lib/utils';
import { useOccasionOptions } from '@/lib/hooks/use-translated-constants';
import type { FeaturedOccasion } from '@/lib/types';

export const OCCASION_CONFIG: Record<
  FeaturedOccasion,
  { icon: React.ReactNode; color: string }
> = {
  casual: {
    icon: <Shirt className="h-4 w-4" />,
    color:
      'hover:border-primary/50 hover:bg-primary/5 data-[selected=true]:border-primary data-[selected=true]:bg-primary/10 data-[selected=true]:text-primary',
  },
  office: {
    icon: <Briefcase className="h-4 w-4" />,
    color:
      'hover:border-primary/50 hover:bg-primary/5 data-[selected=true]:border-primary data-[selected=true]:bg-primary/10 data-[selected=true]:text-primary',
  },
  formal: {
    icon: <GlassWater className="h-4 w-4" />,
    color:
      'hover:border-primary/50 hover:bg-primary/5 data-[selected=true]:border-primary data-[selected=true]:bg-primary/10 data-[selected=true]:text-primary',
  },
  date: {
    icon: <Heart className="h-4 w-4" />,
    color:
      'hover:border-primary/50 hover:bg-primary/5 data-[selected=true]:border-primary data-[selected=true]:bg-primary/10 data-[selected=true]:text-primary',
  },
  sporty: {
    icon: <Dumbbell className="h-4 w-4" />,
    color:
      'hover:border-primary/50 hover:bg-primary/5 data-[selected=true]:border-primary data-[selected=true]:bg-primary/10 data-[selected=true]:text-primary',
  },
  outdoor: {
    icon: <TreePine className="h-4 w-4" />,
    color:
      'hover:border-primary/50 hover:bg-primary/5 data-[selected=true]:border-primary data-[selected=true]:bg-primary/10 data-[selected=true]:text-primary',
  },
};

const OTHER_OCCASION_CONFIG = {
  icon: <Tag className="h-4 w-4" />,
  color:
    'hover:border-primary/50 hover:bg-primary/5 data-[selected=true]:border-primary data-[selected=true]:bg-primary/10 data-[selected=true]:text-primary',
};

function configFor(value: string) {
  return value in OCCASION_CONFIG
    ? OCCASION_CONFIG[value as FeaturedOccasion]
    : OTHER_OCCASION_CONFIG;
}

interface OccasionChipsProps {
  selected: string | null;
  onSelect: (occasion: string) => void;
  extraOccasions?: readonly (string | null | undefined)[];
}

export function OccasionChips({ selected, onSelect, extraOccasions = [] }: OccasionChipsProps) {
  const occasions = useOccasionOptions([...extraOccasions, selected]);
  return (
    <div className="flex flex-wrap gap-2">
      {occasions.map((occasion) => {
        const config = configFor(occasion.value);
        return (
          <button
            key={occasion.value}
            type="button"
            onClick={() => onSelect(occasion.value)}
            data-selected={selected === occasion.value}
            className={cn(
              'inline-flex items-center gap-2 px-4 py-2.5 rounded-full border-2 transition-all',
              'border-muted bg-background',
              config.color,
              'focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-primary/50'
            )}
          >
            {config.icon}
            <span className="text-sm font-medium">{occasion.label}</span>
          </button>
        );
      })}
    </div>
  );
}
