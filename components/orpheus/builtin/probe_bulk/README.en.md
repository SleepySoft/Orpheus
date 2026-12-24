# Bulk value probe

Copies each explicit f32 bulk delivery into the read-only `values` probe, leaving the producer untouched. Configure channels and elements (product ≤1024). The first channels×elements values follow the producer's memory order; the remainder of the fixed 1024-element readback is zero. No output drive, audio conversion, processing-time allocation or file I/O. Reset clears the array. Useful for adaptive weights and other numeric arrays. The graph determines the array semantics. Not independently admitted to isolated graph debugging.
