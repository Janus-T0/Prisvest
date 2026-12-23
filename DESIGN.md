# Prisvest Design System (Original Palette + Refined Layout & Typography)

Preserves Prisvest's **original monochrome chrome and vivid chart/heatmap color palette**, paired with cleaner layout, alignment, spacing, and typography.

## Color Tokens (Original)

Defined in [common.css](static/css/common.css).

| Token | Dark | Light |
| --- | --- | --- |
| `--page` / `--sidebar-bg` | `#000000` | `#EFEFEF` |
| `--surface` | `#050505` | `#F7F7F7` |
| `--surface-solid` | `#080808` | `#F7F7F7` |
| `--surface2` | `#0C0C0C` | `#E8E8E8` |
| `--surface-hover` | `#141414` | `#DFDFDF` |
| `--ink` / `--ink2` / `--ink3` | `#FFFFFF` / `#C2C2C2` / `#949494` | `#0A0A0A` / `#4D4D4D` / `#737373` |
| `--border` / `--border-strong` | `rgba(255,255,255,.18)` / `rgba(255,255,255,.46)` | `rgba(0,0,0,.15)` / `rgba(0,0,0,.42)` |
| `--good` / `--bad` / `--warn` | `#00D26A` / `#FF4557` / `#FFB020` | `#00994D` / `#E0243C` / `#D97706` |

### Chart & Heatmap Tokens (Original)

- Investment (`dash.css`):
  - Dark: `--s1:#3B82F6; --s2:#FACC15; --s3:#10B981; --s4:#FB923C; --s5:#D946EF; --s6:#F43F5E; --s7:#22D3EE; --s8:#94A3B8; --sk-consume:#F59E0B;`
  - Light: `--s1:#2563EB; --s2:#D97706; --s3:#059669; --s4:#EA580C; --s5:#C026D3; --s6:#E11D48; --s7:#0891B2; --s8:#64748B; --sk-consume:#D97706;`
- Books (`books.css`):
  - Dark: `--chart-1:#00D26A; --chart-2:#FF4D6D; --bar-1:#3B82F6; --bar-rest:rgba(59,130,246,.48); --heat-1:#131F35; --heat-2:#1A3056; --heat-3:#224A8C; --heat-4:#2F6AE0; --heat-5:#60A5FA;`
  - Light: `--chart-1:#00994D; --chart-2:#E11D48; --bar-1:#2563EB; --bar-rest:rgba(37,99,235,.48); --heat-1:#EFF6FF; --heat-2:#BFDBFE; --heat-3:#3B82F6; --heat-4:#2563EB; --heat-5:#1E40AF;`

## Layout & Typography Refinements Kept

- 204px fixed sidebar with balanced spacing and lightweight footer controls.
- Consistent `8px / 6px / 4px` border radius and smooth `cubic-bezier(0.2, 0.8, 0.2, 1)` transitions (no infinite decorative animations or bounce easing).
- Investment holdings table: fund name left-aligned with generous width; all numeric columns right-aligned (`tabular-nums`).
- Action card (`本月行动`): `auto-fit` columns so 2 or 3 items fill evenly with no empty gap.
- Recessed metric strips (`.hero-metrics`, `.act-rows`) with hairline column dividers instead of nested bordered boxes.
- Books page: 2-row toolbar (search/filters above, options/actions below), borderless scrollable `.tablewrap` with `10px 12px` cell padding, and direct import CTA in empty state.
