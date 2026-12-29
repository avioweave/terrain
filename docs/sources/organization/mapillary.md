# Mapillary (street-level photos)

| | |
|---|---|
| Publisher | Mapillary (Meta Platforms), photos uploaded by contributors |
| Dataset | street-level images and their machine-detected map features (traffic signs, points) |
| Landing page | https://www.mapillary.com/ ; API https://www.mapillary.com/developer/api-documentation |
| License | Photos: CC BY-SA 4.0 (Mapillary terms, section 3(b)); some contributor datasets are CC BY-NC-SA and must be filtered out. Anything traced or derived from the photos is share-alike. |
| Credit line | per photo: the image title linked to Mapillary, the contributor's user name, "CC BY-SA 4.0"; plus the Mapillary logo and link wherever photos or data from them are shown |
| Status | **evaluated, manual follow-up only**: not read by any code in this repo |
| Checked | 2026-12-29 |

## Why it is not used automatically

- The Graph API needs a personal access token: an anonymous request
  (`https://graph.mapillary.com/images?bbox=...`) answers `{"error": {"message": "Invalid OAuth 2.0 Access Token",
  "code": 190}}`. Getting one needs an account and a registered app (read scope), which is the user's own decision.
- Facts read off the photos (gate arms, signal masts, whistle posts) would carry the share-alike condition. The rail
  package is ODbL; mixing in CC BY-SA facts would need a separate, share-alike layer and per-photo credits.

## How it can still help

Use the photos as a hint of where to look (on the website, or through the API with your own token), the same way
as Street View: enter as a correction only what you then saw on site or measured on public-domain imagery (NAIP,
VBMP), so the corrections file carries no share-alike condition. Keeping a separate CC BY-SA layer with per-photo
credits would also work, but is not built. In Warren
County the coverage map built from Mapillary's vector tiles shows about 20% of road miles covered, mostly 2025 town
streets; rural crossings are thin.

## Privacy

Mapillary blurs faces and plates; never un-blur, never re-host the photos, and keep residences out of any figure.
