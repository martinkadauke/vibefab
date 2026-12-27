# -*- coding: utf-8 -*-
"""vibemill app: web interface for iPad (landscape), PC and Android phone.

Standard library + FastAPI only. Heavy computations (CAM, checker) run as a separate process on the compute server or the PC (rechnen.py), never in the server itself. The mill is never started or moved.
"""
