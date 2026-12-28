From elide-dev/components at a36ff896d538b5bb181a8eebbfbdfbe23d441f70 under LICENSE-MIT.
Copy packages/tokens/src/tokens.css and packages/ui/src/coverage.css unchanged.
To regenerate coverage.js, build this entry from the components root with
`bun build rex-entry.ts --target=browser --format=iife > coverage.js`.

```ts
import {coverageMark} from "./packages/ui/src/lib/coverage-color.ts";
globalThis.coverageMark = coverageMark;
```
