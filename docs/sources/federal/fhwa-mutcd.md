# Federal Highway Administration (FHWA): MUTCD and Standard Highway Signs and Markings

| | |
|---|---|
| Publisher | US DOT Federal Highway Administration, Office of Transportation Operations |
| Datasets | Manual on Uniform Traffic Control Devices (MUTCD) 2009 Edition, Part 3 (Markings) and Part 9 (Bicycles); MUTCD 11th Edition (2023); Standard Highway Signs and Markings (SHS), Pavement Markings chapter |
| Landing pages | https://mutcd.fhwa.dot.gov/htm/2009/part3/part3a.htm ; https://mutcd.fhwa.dot.gov/htm/2009/part3/part3b.htm ; https://mutcd.fhwa.dot.gov/kno_11th_Edition.htm ; https://mutcd.fhwa.dot.gov/SHSe/pavement.pdf |
| Format | HTML (MUTCD sections), PDF (SHS drawings) |
| Cadence | rare (editions years apart; the 11th Edition was issued in December 2023) |
| License | Public domain (US government work, 17 U.S.C. 105) |
| Credit line | Marking shapes and dimensions after FHWA MUTCD (2009, 2023) and Standard Highway Signs and Markings. |
| Status | **used** (through the avioweave-decals catalog: road-marking shapes and line styles that `avt.markings` matches detections against) |
| Checked | 2026-12-29 (section pages and the SHS PDF returned 200; section numbers and dimensions read from the pages) |

## License and how it was verified

The MUTCD is a federal regulation incorporated by reference (23 CFR 655); the manual and the SHS book are produced by
FHWA and carry no license text. As US government works they have no copyright, so the shapes may be redrawn freely.

## How to download

```sh
curl -sLO https://mutcd.fhwa.dot.gov/htm/2009/part3/part3b.htm
curl -sLO https://mutcd.fhwa.dot.gov/SHSe/pavement.pdf      # arrow, letter and symbol detail drawings
```

Nothing is parsed by code: a person reads the dimensions and writes them into the decals catalog generator.

## What we use

- 2009 Section 3A.06: normal line 4-6 in; broken lines 10 ft segments with 30 ft gaps; dotted lines 2 ft / 2-6 ft
  (extensions) and 3 ft / 9 ft (lane lines). `avt.markings` classifies line runs into these patterns.
- 2009 Sections 3B.16 (stop lines 12-24 in, yield triangles), 3B.18 (crosswalk lines 6-24 in, at least 6 ft wide;
  continental bars 12-24 in with 12-60 in gaps), 3B.19 (parking space markings white), 3B.20 (word letters 6 ft or
  more; lane-use arrows; ISA marking, Figure 3B-22), Figure 3B-24 (arrows).
- SHS Pavement Markings pages 10-8, 10-10 (arrow lengths and turn radii), 10-1 to 10-7 (elongated alphabet
  proportions), 10-16 (bicycle symbol 72 in), 10-22 (ISA symbol 28 x 24 in, 3 in stroke).

## Known gaps

- Real markings vary by state and age (VDOT details differ in places); the catalog stores the national shapes.
- Head widths and some branch heights were read from the SHS drawing grid (about +-3 in); they are flagged in the
  catalog's `dims_note`.
