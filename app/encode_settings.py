"""How hard FFmpeg works on each video a Short passes through.

In-between videos are read once by the next step and thrown away, so they are
written fast and big. Only the last one is worth squeezing small.
"""

IN_BETWEEN = ("-preset", "ultrafast", "-crf", "16")
FINAL = ("-preset", "faster", "-crf", "18")
