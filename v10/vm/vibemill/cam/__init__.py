# -*- coding: utf-8 -*-
"""vibemill CAM: deterministically turns a 3D model (STL, 3MF, OBJ; STEP via FreeCAD) into ready-to-mill G-code.

Flow (job.py): load mesh -> choose orientation (6 sides up) -> height field (target, Z0 = board top) ->
roughing in layers (flat end mill, allowance) -> finishing as raster (drop cutter) -> cutting free with tabs
or skin -> post-processor (post_carvera) -> checker (height-field mode) -> instructions + setup sheets.
No AI: same input = same bytes (rule P02). Needs numpy, scipy, shapely, matplotlib (contourpy) in the
versions of the compute server environment cnc-py312.
"""
