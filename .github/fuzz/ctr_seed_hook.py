"""Include the actual generator argument in the fuzzer's per-case output buffer."""
from fuzz import BaseHook


class Hook(BaseHook):
    def before_generate(self, args):
        print(f"CTR reproduction seed: {args.seed}", flush=True)
