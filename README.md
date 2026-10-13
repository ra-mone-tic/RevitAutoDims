# Auto Dims for Revit (pyRevit)

[Русская версия](README.ru.md)

A pyRevit button that places dimension chains on a Revit **plan view**: walls, pylons and columns relative to grids, the way a person would draw them. Tested in Revit 2025.

## Installation

1. Install [pyRevit](https://github.com/pyrevitlabs/pyRevit/releases) (download the installer from Releases and run it).
2. Copy the folder `en/AutoDims.extension` (from this repository) to:

   `C:\Users\<username>\AppData\Roaming\pyRevit\Extensions`

3. Restart Revit (or click **pyRevit > Reload**). The **AutoDims** tab with the **Auto Dims** button appears.

> A Russian version is in `ru/AutoDimsRU.extension`. Install only one of them.

## How it works

- **Through chains:** one chain per side of the whole selection - faces of elements and grid lines that pass through short elements.
- **Local chains:** elements hidden behind neighbours and walls with openings get their own chains.
- **Grid chain:** grid-to-grid dimensions with an overall dimension, placed under the grid bubbles.
- **Layout:** spacing is set in mm on paper and scaled by the view scale. Small numbers are moved onto leaders in a staggered pattern so they do not overlap each other, dimension lines, grids or elements.
- **Safe to repeat:** the whole result is one undo step (Ctrl+Z); identical dimensions are not duplicated; dimensions already on the view are treated as obstacles.

## Usage

1. Open a plan view.
2. Select grids, walls and columns (before clicking the button, or with a selection window after).
3. Click **Auto Dims**, review the settings (the defaults suit most plans) and click **Build**.
4. Read the report in the output window: it lists what was placed and what was skipped.

**Dimension type.** Create a linear dimension type with 45-degree ticks, text height 2.5-3.5 mm and text above the line, and choose it in the settings window. By default the project's default type is used.

## Settings

Checkboxes:

| Setting | Default | Effect |
|---|---|---|
| Through chains on the sides | on | One common chain on each side of the selection |
| Grid-to-grid chain | on | Dimensions between adjacent grids |
| Overall dimension between the extreme grids | on | One dimension from first to last grid (3+ grids) |
| Only grids with a bubble on this view | on | Auxiliary grids without bubbles are ignored |
| Local dimensions for hidden elements | on | Short chains for elements not in the common chains |
| Dimensions for wall openings | on | Opening widths and piers |
| Numbers do not lie on grid lines | on | Fewer overlaps with grids, more leaders |
| Overall dimension over each element chain | off | Adds a total above each chain |
| Duplicate identical chains on the opposite side | off | Places both sides even if identical |

Numbers:

| Setting | Default | Range | Effect |
|---|---|---|---|
| Offset from outline to first line | 10 mm on paper | 10-30 | Distance from the building to the first dimension line |
| Step between dimension lines | 8 mm on paper | 7-20 | Distance between parallel lines |
| Leader levels for small numbers | 3 | 1-6 | More levels - fewer overlaps, wider band |
| Gap within which walls count as one building | 2000 mm | 200-10000 | Smaller - more separate groups |
| Maximum extension line length to far elements | 4000 mm | 1000-15000 | Larger - more faces in the through chain |

The 10 mm and 7 mm minimums follow the Russian drafting standard GOST 2.307-2011.

## Notes

- Plan views only; at least one grid and one wall/column must be selected.
- Fractional values (for example 649.9) mean the model itself has sub-millimetre offsets between faces; they are shown as they are.
- Elements for which no free place is found are skipped and listed in the report.

## Credits and license

Based on [DimensionAuto](https://github.com/aiamkovoi/DimensionAuto) by Aleksandr Iamkovoi (MIT). Released under the MIT license, see [LICENSE](LICENSE).
