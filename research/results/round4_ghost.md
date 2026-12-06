# Population Round 4 - Ghost floor lift (34 -> 75/120)

## Target selection
Floor bots at 34: shutter, ghost, farmer. Ghost flagged twice: (a) it lost
4 games to DUMMY - the 19/120 baseline bot, a red-flag specific hole;
(b) it was a -4 collateral of round 3 (stonewall's new weapons).

## Forensics (dummy 17954285 side T, ghost 0 vs 712.5 @ 1137 frames)
- t=13-17: ghost walks the TOP BORDER westward (y frozen at 7.31), then
  freezes in the corner (-13.3, 7.31) at t=17 with v=(0,0).
- Bleeds 477 -> 247 -> 197 -> 147 -> 97 -> 47 -> 0 while the zone closes.
- Mechanism: the zone-avoid branch (t>12, outside zx-2/zy-2) moved
  `-u * 0.4` - AWAY FROM THE ENEMY.  With the enemy at x=+10 and ghost on
  the top border, -u points into the top-left corner.  The border stops
  the hull; the escape command keeps grinding the wall.  A textbook
  corner-pinned zone-bleed death - the same death class Vulture's rush
  285080862 wedge fixed on the main agent.

## Fix (ghost-personality-fitted: the legs ARE the identity)
Replaced the escape vector: zone-inward along the violated axis (both
axes violated -> diagonal in), blended with the orbit tangent on the
free axis so the assassin keeps moving laterally.  Plus a deep-bleed
dash (outside zx+1/zy+1, cd_da==0 -> dash inward; inward = away from
wall, so the dash collision rule cannot re-pin).

## Validation
- dummy 17954285: ghost now wins BOTH sides (460/0 and 580/0).
- RR v19 (1260 jobs, 0 errors): **ghost 34 -> 75 (+41, biggest single
  round lift of the loop)**; Vulture holds **120/120**.
- Collateral (expected under balance-from-the-top): the bots that were
  farming ghost's corner-bleed lost their free wins - turtle -6,
  joker -6, harasser/dancer/kite/stonewall/farmer/dummy -4, sentinel -3,
  shutter -2.  Nobody improved except ghost: the floor lifted by fixing
  a real hole, not by nerfing anyone.

## Next-round training signal
turtle and joker dropped most (-6): they had become ghost-dependent for
wins.  Farmer (30) and shutter (32) are now the floor; dummy at 15 is
losing even more of its ghost hunts.
