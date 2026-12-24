# Safar UI Screenshot Catalog

Captured at 2× Retina resolution (`deviceScaleFactor: 2`) from the live **SafarUI** app (`src/` untouched) plus isolated multi-variant component renders using the real components and styles.

- **Total screenshots:** 68 PNG files across 4 folders
- **Pages (`pages/`):** 14 full-page & responsive views (including `Tickets` & `Stays`)
- **Components (`components/`):** 29 captures covering all 22 files in `src/components/` + arrival header bar
- **Overlays (`overlays/`):** 10 drawers & dev event console tabs (including mobile slide-over sidebar)
- **States (`states/`):** 15 contextual popovers, banners, conflicts, trip switcher & confirmed reservation states

> **Brand pass updated (v3.0):** All 60 screenshots reflect the new **`SAFɅR`** brand identity (`Bodoni Moda` + custom barless peak `Λ`, `Instrument Serif`, `Urbanist`, `IBM Plex Mono`, warm ivory/obsidian/sunwash palette, Keepsake Travel Kit journal, and the mobile `DestinationCover` overlap fix). **`VoiceCompanion.tsx`** and **`TransitTicket.tsx`** were kept completely untouched as requested.

---

## 1. Pages & Full Views (`assets/pages/`)

| File | Description | Source | Remarks |
| --- | --- | --- | --- |
| [01-arrival-desktop.png](./pages/01-arrival-desktop.png) | Arrival landing screen (1440×900) | `src/App.tsx`, `ArrivalCanvas.tsx` | |
| [02-arrival-mobile.png](./pages/02-arrival-mobile.png) | Arrival landing screen (390×844 mobile) | `src/App.tsx`, `ArrivalCanvas.tsx` | |
| [03-destination-compare-desktop.png](./pages/03-destination-compare-desktop.png) | Open-ended budget discovery & candidate grid (full page) | `src/App.tsx`, `DestinationCompare.tsx`, `SafarMap.tsx` | |
| [04-explore-rishikesh-viewport.png](./pages/04-explore-rishikesh-viewport.png) | Active Explore workspace above the fold (with floating dock) | `src/App.tsx` | |
| [05-explore-rishikesh-fullpage.png](./pages/05-explore-rishikesh-fullpage.png) | Complete scrolling Explore workspace (full page) | `src/App.tsx` | |
| [06-explore-rishikesh-mobile-canvas.png](./pages/06-explore-rishikesh-mobile-canvas.png) | Mobile Explore canvas view (390×844, full page) | `src/App.tsx` | |
| [07-explore-rishikesh-mobile-map.png](./pages/07-explore-rishikesh-mobile-map.png) | Mobile Explore map pane (390×844) | `src/App.tsx`, `SafarMap.tsx` | |
| [08-map-view-desktop.png](./pages/08-map-view-desktop.png) | Dedicated full-width Map workspace view | `src/App.tsx`, `SafarMap.tsx` | |
| [09-itinerary-desktop-fullpage.png](./pages/09-itinerary-desktop-fullpage.png) | Itinerary workspace with booking preview, timeline & ledger (full page) | `src/App.tsx`, `ItineraryPanel.tsx`, `BookingPreviewPanel.tsx` | |
| [10-journal-desktop-fullpage.png](./pages/10-journal-desktop-fullpage.png) | Travel Journal document & packing checklist with sidebar (full page) | `src/App.tsx`, `JournalDocument.tsx` | |
| [11-tickets-desktop-viewport.png](./pages/11-tickets-desktop-viewport.png) | Reservations → Tickets view above the fold (suggested state) | `src/components/TicketsView.tsx`, `TransitTicket.tsx` | |
| [12-tickets-desktop-fullpage.png](./pages/12-tickets-desktop-fullpage.png) | Reservations → Tickets full page (with comparison table) | `src/components/TicketsView.tsx` | |
| [13-stays-desktop-viewport.png](./pages/13-stays-desktop-viewport.png) | Reservations → Stays view above the fold | `src/components/StaysView.tsx` | |
| [14-stays-desktop-fullpage.png](./pages/14-stays-desktop-fullpage.png) | Reservations → Stays full page | `src/components/StaysView.tsx` | |

---

## 2. Components (`assets/components/`)

Every one of the 19 component files in `src/components/` plus the persistent header chrome is represented here.

| File | Component / Variant | Source | Remarks |
| --- | --- | --- | --- |
| [01-safar-logo.png](./components/01-safar-logo.png) | `SafarLogo` — `SAFɅR` wordmark, brand card lockup & compact sun-disc `Λ` monogram | `src/components/SafarLogo.tsx` | |
| [02-header-bar-arrival.png](./components/02-header-bar-arrival.png) | Header Bar — Arrival mode | `src/App.tsx` | |
| [03-header-bar-workspace.png](./components/03-header-bar-workspace.png) | Header Bar — Workspace mode with view switcher tabs | `src/App.tsx` | |
| [04-arrival-canvas.png](./components/04-arrival-canvas.png) | `ArrivalCanvas` — headline, rings, voice orb, dock, starters & resume | `src/components/ArrivalCanvas.tsx` | |
| [05-voice-companion-all-states.png](./components/05-voice-companion-all-states.png) | `VoiceCompanion` — all 8 states (`hero` & `compact` scales) | `src/components/VoiceCompanion.tsx` | |
| [06-dimensional-icons.png](./components/06-dimensional-icons.png) | `DimensionalIcons` — `TransitEmblem`, `TravellerFigure` & `WeatherGlyph` | `src/components/DimensionalIcons.tsx` | |
| [07-companion-dock.png](./components/07-companion-dock.png) | `CompanionDock` — floating frosted dock with quick prompts & caption | `src/components/CompanionDock.tsx` | |
| [08-destination-cover.png](./components/08-destination-cover.png) | `DestinationCover` — default AI hero cover & weather badge | `src/components/DestinationCover.tsx` | |
| [09-destination-cover-picker-open.png](./components/09-destination-cover-picker-open.png) | `DestinationCover` — AI cover swap gallery open | `src/components/DestinationCover.tsx` | |
| [10-contextual-controls-bar.png](./components/10-contextual-controls-bar.png) | `ContextualControls` — compact inline pill bar | `src/components/ContextualControls.tsx` | |
| [11-live-journey-board.png](./components/11-live-journey-board.png) | `LiveJourneyBoard` — crew figurines, weather tile, budget bar & essentials | `src/components/LiveJourneyBoard.tsx` | |
| [12-research-strip-done.png](./components/12-research-strip-done.png) | `ResearchStrip` — completed 4-step research snapshot | `src/components/ResearchStrip.tsx` | |
| [13-research-strip-active.png](./components/13-research-strip-active.png) | `ResearchStrip` — in-progress state with spinner & Interrupt | `src/components/ResearchStrip.tsx` | |
| [14-transit-ticket-bus.png](./components/14-transit-ticket-bus.png) | `TransitTicket` — Overnight AC Volvo Bus (`savesNight`) | `src/components/TransitTicket.tsx` | |
| [15-transit-ticket-train.png](./components/15-transit-ticket-train.png) | `TransitTicket` — Rail ticket with QR matrix stub | `src/components/TransitTicket.tsx` | |
| [16-transit-ticket-flight.png](./components/16-transit-ticket-flight.png) | `TransitTicket` — Flight boarding pass with barcode stub | `src/components/TransitTicket.tsx` | |
| [17-transit-ticket-cab.png](./components/17-transit-ticket-cab.png) | `TransitTicket` — Private SUV road pass | `src/components/TransitTicket.tsx` | |
| [18-experience-cards.png](./components/18-experience-cards.png) | `ExperienceCards` — filter row & 8 recommendation cards | `src/components/ExperienceCards.tsx` | |
| [19-destination-compare.png](./components/19-destination-compare.png) | `DestinationCompare` — candidate destination grid | `src/components/DestinationCompare.tsx` | |
| [20-itinerary-panel.png](./components/20-itinerary-panel.png) | `ItineraryPanel` — ticket, stay strip, timeline & budget ledger | `src/components/ItineraryPanel.tsx` | |
| [21-journal-document.png](./components/21-journal-document.png) | `JournalDocument` — postcard cover, keepsake Trip Plan pass w/ sunwash stub, timeline & packing list | `src/components/JournalDocument.tsx` | |
| [22-safar-map-regional.png](./components/22-safar-map-regional.png) | `SafarMap` — regional India candidate pins | `src/components/SafarMap.tsx` | |
| [23-safar-map-corridor.png](./components/23-safar-map-corridor.png) | `SafarMap` — Delhi → Rishikesh corridor polyline | `src/components/SafarMap.tsx` | |
| [24-safar-map-local.png](./components/24-safar-map-local.png) | `SafarMap` — local Rishikesh pins, stay marker & green dashed loop | `src/components/SafarMap.tsx` | |
| [25-booking-preview-awaiting.png](./components/25-booking-preview-awaiting.png) | `BookingPreviewPanel` — awaiting explicit confirmation | `src/components/BookingPreviewPanel.tsx` | |
| [26-booking-preview-confirmed.png](./components/26-booking-preview-confirmed.png) | `BookingPreviewPanel` — approved / confirmed state | `src/components/BookingPreviewPanel.tsx` | |
| [27-async-state-boundary-all-states.png](./components/27-async-state-boundary-all-states.png) | `AsyncStateBoundary` — `loading`, `partial`, `empty` & `error` | `src/components/AsyncStateBoundary.tsx` | |
| [28-dev-event-panel-button.png](./components/28-dev-event-panel-button.png) | `DevEventPanel` — floating bottom-right trigger pill | `src/components/DevEventPanel.tsx` | |
| [29-sidebar-nav.png](./components/29-sidebar-nav.png) | `SidebarNav` — grouped workspace rail (no `Ask Safar` card) | `src/components/SidebarNav.tsx` | |

---

## 3. Overlays & Drawers (`assets/overlays/`)

| File | Overlay / Tab | Source | Remarks |
| --- | --- | --- | --- |
| [01-drawer-my-trips.png](./overlays/01-drawer-my-trips.png) | `DrawerSheet` — My Trips (pre-seeded Udaipur trip) | `src/components/DrawerSheet.tsx` | |
| [02-drawer-saved.png](./overlays/02-drawer-saved.png) | `DrawerSheet` — Saved (populated bookmark card) | `src/components/DrawerSheet.tsx` | |
| [03-drawer-saved-empty.png](./overlays/03-drawer-saved-empty.png) | `DrawerSheet` — Saved (empty state) | `src/components/DrawerSheet.tsx` | |
| [04-drawer-profile.png](./overlays/04-drawer-profile.png) | `DrawerSheet` — Profile & voice settings | `src/components/DrawerSheet.tsx` | |
| [05-drawer-transcript.png](./overlays/05-drawer-transcript.png) | `DrawerSheet` — Conversation transcript | `src/components/DrawerSheet.tsx` | |
| [06-dev-panel-actions-tab.png](./overlays/06-dev-panel-actions-tab.png) | `DevEventPanel` — Actions tab & registered actions list | `src/components/DevEventPanel.tsx` | |
| [07-dev-panel-json-tab.png](./overlays/07-dev-panel-json-tab.png) | `DevEventPanel` — Raw JSON event dispatcher tab | `src/components/DevEventPanel.tsx` | |
| [08-dev-panel-state-tab.png](./overlays/08-dev-panel-state-tab.png) | `DevEventPanel` — Live serialized state snapshot tab | `src/components/DevEventPanel.tsx` | |
| [09-dev-panel-log-tab.png](./overlays/09-dev-panel-log-tab.png) | `DevEventPanel` — Live event log tab (after scripted journey) | `src/components/DevEventPanel.tsx` | |
| [10-mobile-sidebar-drawer.png](./overlays/10-mobile-sidebar-drawer.png) | `SidebarNav` — mobile slide-over drawer (with green confirmed dots) | `src/components/SidebarNav.tsx` | |

---

## 4. Popovers, Banners & Edge States (`assets/states/`)

| File | State / Sub-view | Source | Remarks |
| --- | --- | --- | --- |
| [01-controls-popover-route.png](./states/01-controls-popover-route.png) | `ContextualControls` — Route popover | `src/components/ContextualControls.tsx` | |
| [02-controls-popover-travellers.png](./states/02-controls-popover-travellers.png) | `ContextualControls` — Group size stepper popover | `src/components/ContextualControls.tsx` | |
| [03-controls-popover-date.png](./states/03-controls-popover-date.png) | `ContextualControls` — Month, duration & flexibility popover | `src/components/ContextualControls.tsx` | |
| [04-controls-popover-budget.png](./states/04-controls-popover-budget.png) | `ContextualControls` — Budget target slider popover | `src/components/ContextualControls.tsx` | |
| [05-controls-popover-prefs.png](./states/05-controls-popover-prefs.png) | `ContextualControls` — Interests, transport & dietary popover | `src/components/ContextualControls.tsx` | |
| [06-change-highlight-undo-bar.png](./states/06-change-highlight-undo-bar.png) | Surgical change highlight & Undo notice bar | `src/components/ContextualControls.tsx` | |
| [07-budget-conflict-resolver.png](./states/07-budget-conflict-resolver.png) | Budget conflict trade-off resolver card (Flight + Boutique over ₹5,000) | `src/components/ContextualControls.tsx` | |
| [08-experience-compare-table.png](./states/08-experience-compare-table.png) | Inline experience comparison table | `src/components/ExperienceCards.tsx` | |
| [09-experience-filter-empty.png](./states/09-experience-filter-empty.png) | Empty / all-dismissed recovery state | `src/components/ExperienceCards.tsx` | |
| [10-inspiration-match-banner.png](./states/10-inspiration-match-banner.png) | Inspiration photo/link matched destination banner | `src/App.tsx` | |
| [11-arrival-link-mode-and-error.png](./states/11-arrival-link-mode-and-error.png) | `ArrivalCanvas` — `error_recovery` state, mic warning & pasted link | `src/components/ArrivalCanvas.tsx` | |
| [12-workspace-error-banner.png](./states/12-workspace-error-banner.png) | Recoverable workspace error banner (`PROVIDER_TIMEOUT`) | `src/App.tsx` | |
| [13-booking-preview-loading-and-error.png](./states/13-booking-preview-loading-and-error.png) | `BookingPreviewPanel` — `loading` & `error` states | `src/components/BookingPreviewPanel.tsx` | |
| [14-sidebar-trip-switcher-open.png](./states/14-sidebar-trip-switcher-open.png) | `SidebarNav` — My Trips dropdown switcher expanded | `src/components/SidebarNav.tsx` | |
| [15-tickets-confirmed-state.png](./states/15-tickets-confirmed-state.png) | `TicketsView` — confirmed booking reference & `Booked` status | `src/components/TicketsView.tsx` | |
