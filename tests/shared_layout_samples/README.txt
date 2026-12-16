Three sprite folders written by the shared sprite tool itself (repository sprite-expression-workflow, branch feat/quick-worlds-move,
commit 0437825), not by hand: the plugin's reader is tested against what the tool writes, so the two read one documented layout.

  drawn/     full-body neutral and happy with thigh and ankle crops, and the drawn chest neutral and happy
             (the tool's tests/test_quick_worlds_part1.py complete_world)
  backdrop/  full-body neutral and happy with chest, thigh and ankle crops, and the backdrop chest-up picture beside each chest crop
             (tests/test_quick_worlds_part2.py backdrop_world, then lock)
  kept/      a neutral replaced on a decision, with its happy expression kept from the earlier neutral
             (tests/test_quick_worlds_part2.py kept_world, then lock --replace --decision)

Only world.json, the character record and sprites/ are kept (the diagnostics folder is not read by the plugin). The prompts in the
tool's tests are minimal; tests/test_shared_layout_samples.py copies a sample to a temporary folder and gives each prompt the
"Pose and expression" line a real method prompt has. Never edit these files by hand.
