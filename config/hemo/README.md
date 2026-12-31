# Library tables for hemo

These three tables come from `games/bustinout` of the hemolysis repo at commit 927d3a6. The README there describes their columns. They hold what cannot be computed from the code of `default.xbe`: library names, signatures, comments and types.

With `orig/default.xbe`, `config/symbols.txt` and these tables hemo has all that it needs. It finds the function bodies, references, data, strings and stack variables itself, and it reads no file of a Ghidra project.

`config/hemo.json` names this folder. To change a fact, edit it in hemolysis, copy the three files here again and update the commit above.
