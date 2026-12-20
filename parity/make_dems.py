"""Write the synthetic DEMs of the parity check: make_dems.py OUTPUT_DIR"""

import os
import sys

import numpy as np
import rasterio
from rasterio.transform import from_origin
from scipy import ndimage

PIXEL_DEG = 0.0001
NODATA = -9999.0


def layout():
    """The synthetic DEM of the two test suites."""
    dem = np.full((120, 160), 10.0, dtype=np.float32)
    dem[:, :40] = -5.0
    dem[:, 40:60] = 1.0
    dem[70:90, 100:130] = -3.0
    return dem


def rough():
    """Noisy ground rising eastwards, with gaps in the coverage."""
    height, width = 300, 400
    rng = np.random.default_rng(20250101)

    def noise(sigma):
        field = ndimage.gaussian_filter(rng.standard_normal((height, width)), sigma)
        return field / field.std()

    ramp = np.linspace(-3.0, 7.0, width)
    dem = ramp + 1.5 * noise(12) + 1.0 * noise(1.5) + 0.3 * rng.standard_normal(
        (height, width))

    # Centimetre steps put many cells exactly on the 1.80 m and 3.53 m
    # thresholds, where a float32/float64 mismatch would show.
    dem = np.round(dem, 2)

    # A one-pixel diagonal channel through a wall, ending in a basin: wet only
    # if flooding crosses pixel corners.
    dem[100:160, 200:290] = 9.0
    dem[125:150, 245:280] = 0.0
    for i in range(46):
        dem[100 + i, 199 + i] = 0.5
    # The same basin without a channel must stay dry.
    dem[200:260, 250:330] = 9.0
    dem[215:245, 270:310] = 0.0

    # Stair-stepped seaward limit of the coverage, and enclosed holes.
    for k, edge in enumerate((20, 45, 10, 60, 30, 15)):
        dem[k * 50:(k + 1) * 50, :edge] = NODATA
    dem[225:235, 285:295] = NODATA
    dem[50:62, 120:135] = NODATA
    return dem.astype(np.float32)


def write(path, dem):
    with rasterio.open(
        path, 'w', driver='GTiff', height=dem.shape[0], width=dem.shape[1],
        count=1, dtype='float32', crs='EPSG:4326', nodata=NODATA,
        transform=from_origin(-8.70, 41.00, PIXEL_DEG, PIXEL_DEG),
    ) as dst:
        dst.write(dem, 1)


if __name__ == "__main__":
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    write(os.path.join(out, "layout.tif"), layout())
    write(os.path.join(out, "rough.tif"), rough())
