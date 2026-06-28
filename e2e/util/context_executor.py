"""Context-aware ThreadPoolExecutor that propagates context variables to worker threads."""

import contextvars
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable


class ContextThreadPoolExecutor(ThreadPoolExecutor):
    """
    ThreadPoolExecutor that automatically propagates context variables to worker threads.

    This ensures that ContextVar values (like request_id) are available in
    threads created by the executor, eliminating the need to manually pass
    context variables.

    Usage:
        executor = ContextThreadPoolExecutor(max_workers=10)
        future = executor.submit(my_function, arg1, arg2)

    The function will run with the same context variables as the caller.
    """

    def submit(self, fn: Callable, *args, **kwargs) -> Any:
        """
        Submit a function for execution with context propagation.

        Captures the current context and runs the function within that context
        in the worker thread.
        """
        # Capture the current context
        ctx = contextvars.copy_context()

        # Create a function that runs the original function in the captured context
        def wrapped():
            return ctx.run(fn, *args, **kwargs)

        # Submit the wrapped function
        return super().submit(wrapped)

    def map(self, fn: Callable, *iterables, **kwargs):
        """
        Map a function over iterables with context propagation.

        Note: This uses the same context propagation as submit().
        """
        # Capture the current context
        ctx = contextvars.copy_context()

        def wrapped_fn(*args):
            return ctx.run(fn, *args)

        return super().map(wrapped_fn, *iterables, **kwargs)


def run_in_context(func: Callable, *args, **kwargs) -> Any:
    """
    Run a function in the current context.

    This is useful when you need to run a function in the current context
    but don't want to use the full executor.

    Usage:
        result = run_in_context(my_function, arg1, arg2)
    """
    ctx = contextvars.copy_context()
    return ctx.run(func, *args, **kwargs)


class ContextAwareExecutor:
    """
    Wrapper class that can decorate any executor with context propagation.

    This allows you to add context propagation to any executor that has a
    submit() method.

    Usage:
        base_executor = ThreadPoolExecutor(max_workers=10)
        executor = ContextAwareExecutor(base_executor)
        future = executor.submit(my_function, arg1, arg2)
    """

    def __init__(self, executor):
        self._executor = executor

    def submit(self, fn: Callable, *args, **kwargs) -> Any:
        """Submit a function with context propagation."""
        ctx = contextvars.copy_context()

        def wrapped():
            return ctx.run(fn, *args, **kwargs)

        return self._executor.submit(wrapped)

    def __getattr__(self, name):
        """Delegate all other attribute access to the underlying executor."""
        return getattr(self._executor, name)

    def __enter__(self):
        self._executor.__enter__()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self._executor.__exit__(exc_type, exc_val, exc_tb)

    def shutdown(self, wait=True, cancel_futures=False):
        """Shutdown the executor."""
        self._executor.shutdown(wait=wait, cancel_futures=cancel_futures)
