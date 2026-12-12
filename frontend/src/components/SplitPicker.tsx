// Per-side section picker for split view: a small glass pill showing the
// section currently on that side, opening a menu with every dock destination.
// Also the single source of truth for section icons + label keys, reused by
// the side dock, the mobile bar and the Dock settings tab.

import { useEffect, useRef, useState } from 'react'
import {
  BarChart3,
  Brain,
  Check,
  ChevronDown,
  FolderKanban,
  LayoutDashboard,
  ListTodo,
  MessageCircle,
  Workflow,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { DOCK_SECTIONS, useApp, type NavSection } from '../store/app'
import { useI18n } from '../i18n'

export type SplitSide = 'left' | 'right'

export const SECTION_META: Record<NavSection, { labelKey: string; icon: LucideIcon }> = {
  chat: { labelKey: 'common:nav.chat', icon: MessageCircle },
  overview: { labelKey: 'common:nav.overview', icon: LayoutDashboard },
  pending: { labelKey: 'common:nav.pending', icon: ListTodo },
  projects: { labelKey: 'common:nav.projects', icon: FolderKanban },
  automations: { labelKey: 'common:nav.automations', icon: Workflow },
  usage: { labelKey: 'common:nav.usage', icon: BarChart3 },
  memory: { labelKey: 'common:nav.memory', icon: Brain },
}