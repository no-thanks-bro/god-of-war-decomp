# Where names come from

Facts unless marked "guess". Tables beside this file: `string_users.csv` (every text of the game with the functions that use it),
`tables.csv` (texts paired with functions), `vtables.csv`, `file_borders.csv`, `library_names.csv`, `vu_programs.csv`, `removed.csv`.

The program has no symbols and no class names (virtual tables carry no type information, their first entry is empty).

## Names the program gives to functions

61 calls of `0x175b38` register a script function under a name: the name is the name of the function (`tables.csv`, kind `call`).
In the order of the code: cloth, ArcherShoot, Teleport, RegenHealthBar, BalanceMeter, BalanceMeterRight, GrowTimer, ConcussionBurst, ResetHUD, RepeatPress, TimedPress, SubTrack, Lightning, ShowMedusaHead, MedusaHead, FlashMedusaHead, AimMedusaHead, TriggerMedusaHead, MedusaNuke, EyeBeamOn, EyeBeamOff, ExplodeDeath, PlayEffect, SendBreakEvent, SwitchNavBanks, DeductItem, AddItem, EnableBerserkBlade, DisableBerserkBlade, HideBerserkBlade, BerserkBladeFX, ShowAttachments, HideAttachments, FirstTimeMsg, FlashSprite, Commend, ClearRadius, DetachFromWall, RaiseTheDead, FollowPlayer, SonicScream, Spawn, TurnToRock, UnFreeze, ShowThunderbolt, ChargeThunderbolt, ThrowThunderbolt, TriggerThunderbolt, PlaybackThunderbolt, Entities, BMITurnOffVents, BMIOnPlatform, BMIBrokenPieces, BMINoDodge, GlowEnemyMeter, LeftRightAim, LeftAim, RightAim, Sound, NoShadow, NoPlayerBars.

Other pairs of a text and a function: `/Animation/%s/Navigation/Bank%2d`, `/Player`, `/GlobGame/BloodSpots`.

## Parts of the engine

`0x17d0a0` gives names to about 30 parts, each with a number: Wad, Pro, GO, Anim, Bhvr, Evt, Collision, Script, Camera, Waypoint, Effects, Light, Mat,
Texture, GfxClut, Emitter, Sound (all `...Server`), renMasterSvr, renModelServer, renParticleSvr, renFlashServer, renLineServer, renShadowServer,
renEEPrimSvr, renPrimMaster, renSTriStripSvr, renTriStripSvr, renPtclPrimSvr, renLStripSvr, renFlashPrimSvr, EpiServer.
Guess: classes have these names; which virtual table belongs to which is open.

## Settings

Paths such as `/Player` or `/GlobGame/...` name groups of settings. `0x17db30(group, "Max Hit Points Level 0", &member)` is called once for each
setting, so the text names the member at that offset (seen in `0x1d43d0`, the largest, group `/Player`, 48 texts). The best source for member names.
`0x1b5d70` uses 170 names of the displays (`EnemyMeter_Value2`); what it does with them was not looked at.

## Data archive

`GODOFWAR.TOC`: 1,669 records; 587 WAD, 507 VPK, 436 VAG, 67 PSS, 53 PSW, 19 TXT. `R_*.WAD` are characters and weapons (guess)
(R_HERO0, R_WPN0_0, R_MIN, R_CYW ...), `R_PERM`, `R_SHELL`.
A WAD is a list of entries: type (4 bytes), size (4), name (24), data padded to 16. The type is a number of the part that reads it and, below it, 0x1e. The prefix of the name tells the kind:

| type | names | | type | names |
| --- | --- | --- | --- | --- |
| 0x1e | link to an earlier entry (MAT, FXC, TXR; guess) | | 0x1001e | CXT, SCRX, MDLX |
| 0x28, 0x32 | GroupStart, GroupEnd | | 0x3001e | GFX, PAL, SHG |
| 0x71, 0x72 | TWK (settings) | | 0x4001e | FXC, SCR |
| 0x378, 0x29a | WAD | | 0x6001e | materials |
| 0x3e7 | PopHeap | | 0x7001e | CDV, CDZ |
| 0x70 | MSH, NCV | | 0x8001e | PTC, FLP |
| 0x18 | EntityCount | | 0x16001e, 0x19001e | MDL, ANM |

Other prefixes: SND, ESC, BS, SEM, CAM, ENV, RCM, SEV, WYP, ENZ. Guess: the TWK entries hold the settings of the paths above. The table comes from the first 120 WAD files.
