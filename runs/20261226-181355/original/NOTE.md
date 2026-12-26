# Development run (not an official result)

During this run the browser window lost focus while VisionPsy2 was deciding,
so the click at step 1 landed on another window instead of the mock app. The
checker correctly scored it "not completed" (no click reached the page), while
the agent wrongly reported "done": its after-click check asked VisionPsy2 about
a strip of a different window.

Two fixes followed this run (see agent/loop.py):
1. A fresh screenshot is taken right before every click; if the screen changed
   since the decision, the agent does not click and looks again.
2. "Done" now requires a local screen change (0.05% to 25% of pixels), the row
   still showing the same item, and VisionPsy2 confirming the effect.

The two screenshots taken after the click (step_02_raw.png and
crop_028_effect.png) showed the developer's own desktop and were deleted for
privacy. Everything else from the run is kept as it was.
