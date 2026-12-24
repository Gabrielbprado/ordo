"""The benchmark's documents: templates, the pools they draw from, and the checker.

Nothing is imported here on purpose.  Template modules import `bench.corpus.pools`, and a
package that imported its templates back would make every one of them a circular import.
"""
