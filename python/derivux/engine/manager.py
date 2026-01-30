"""MATLAB Engine pool manager.

Provides connection pooling for concurrent MATLAB operations:
- Pre-initialized pool of engine connections
- Async acquire/release with timeout
- Health checks and reconnection
- Graceful shutdown

Design decisions:
- Pool size defaults to 2 (balances memory vs concurrency)
- Prefers connecting to existing shared sessions
- Uses asyncio.Queue for thread-safe pool management
- Implements context manager protocol for clean acquire/release
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import AsyncIterator, List, Optional, Set
import threading
from datetime import datetime

from .executor import MatlabExecutor
from .errors import MatlabConnectionError, MatlabEngineNotAvailableError
from ..core.state import update_engine, EngineStatus
from ..core.bus import get_system_bus, Events

logger = logging.getLogger(__name__)

# Try to import matlab.engine
try:
    import matlab.engine
    MATLAB_AVAILABLE = True
except ImportError:
    MATLAB_AVAILABLE = False
    matlab = None


@dataclass
class PooledEngine:
    """Wrapper for a pooled engine connection."""
    engine: any
    executor: MatlabExecutor
    created_at: datetime = field(default_factory=datetime.now)
    last_used: datetime = field(default_factory=datetime.now)
    use_count: int = 0
    session_name: Optional[str] = None


class MatlabEnginePool:
    """Pool of MATLAB Engine connections for concurrent operations.

    Manages a fixed-size pool of MATLAB engines, distributing work
    across connections to enable concurrent operations.

    Example:
        pool = MatlabEnginePool(pool_size=2)
        await pool.initialize()

        async with pool.acquire() as executor:
            result = await executor.eval("magic(3)")

        await pool.shutdown()
    """

    def __init__(
        self,
        pool_size: int = 2,
        acquire_timeout: float = 30.0,
        prefer_shared: bool = True
    ):
        """Initialize the engine pool.

        Args:
            pool_size: Number of engine connections to maintain
            acquire_timeout: Default timeout when acquiring an engine
            prefer_shared: If True, connect to existing shared MATLAB sessions
        """
        self._pool_size = pool_size
        self._acquire_timeout = acquire_timeout
        self._prefer_shared = prefer_shared

        self._pool: asyncio.Queue[PooledEngine] = asyncio.Queue(maxsize=pool_size)
        self._all_engines: List[PooledEngine] = []
        self._lock = threading.Lock()
        self._initialized = False
        self._shutting_down = False

    @property
    def pool_size(self) -> int:
        """Get the pool size."""
        return self._pool_size

    @property
    def available_count(self) -> int:
        """Get number of available engines."""
        return self._pool.qsize()

    @property
    def is_initialized(self) -> bool:
        """Check if pool is initialized."""
        return self._initialized

    async def initialize(self) -> None:
        """Initialize the engine pool asynchronously.

        Connects to existing shared sessions if available,
        otherwise starts new MATLAB sessions.
        """
        if self._initialized:
            logger.warning("Pool already initialized")
            return

        if not MATLAB_AVAILABLE:
            raise MatlabConnectionError("MATLAB Engine for Python not installed")

        logger.info(f"Initializing MATLAB engine pool (size={self._pool_size})")
        update_engine(status=EngineStatus.CONNECTING)

        shared_names = []
        if self._prefer_shared:
            # Find existing shared MATLAB sessions
            try:
                shared_names = matlab.engine.find_matlab()
                logger.info(f"Found {len(shared_names)} shared MATLAB sessions")
            except Exception as e:
                logger.warning(f"Could not find shared sessions: {e}")

        # Create pool_size connections
        for i in range(self._pool_size):
            try:
                if i < len(shared_names):
                    # Connect to existing shared session
                    session_name = shared_names[i]
                    logger.info(f"Connecting to shared session: {session_name}")
                    engine = await asyncio.to_thread(
                        matlab.engine.connect_matlab, session_name
                    )
                else:
                    # Start new session
                    logger.info(f"Starting new MATLAB session ({i + 1}/{self._pool_size})")
                    # Use background=True for async startup
                    future = matlab.engine.start_matlab(background=True)
                    engine = await asyncio.to_thread(future.result)
                    session_name = None

                executor = MatlabExecutor(engine)
                pooled = PooledEngine(
                    engine=engine,
                    executor=executor,
                    session_name=session_name
                )

                self._all_engines.append(pooled)
                await self._pool.put(pooled)

            except Exception as e:
                logger.error(f"Failed to create engine {i + 1}: {e}")
                # Continue with remaining engines
                if len(self._all_engines) == 0:
                    # No engines created at all - fail
                    update_engine(status=EngineStatus.ERROR, last_error=str(e))
                    raise MatlabConnectionError(f"Failed to initialize any engines: {e}")

        self._initialized = True

        update_engine(
            status=EngineStatus.CONNECTED,
            pool_size=len(self._all_engines),
            available_engines=self._pool.qsize()
        )

        get_system_bus().emit(Events.MATLAB_CONNECT, {
            'pool_size': len(self._all_engines),
            'shared_sessions': len([e for e in self._all_engines if e.session_name])
        })

        logger.info(f"Pool initialized with {len(self._all_engines)} engines")

    @asynccontextmanager
    async def acquire(
        self,
        timeout: Optional[float] = None
    ) -> AsyncIterator[MatlabExecutor]:
        """Acquire an engine from the pool.

        Args:
            timeout: Maximum time to wait for an engine (uses default if None)

        Yields:
            MatlabExecutor instance

        Raises:
            MatlabEngineNotAvailableError: If no engine available within timeout
            MatlabConnectionError: If pool not initialized
        """
        if not self._initialized:
            raise MatlabConnectionError("Engine pool not initialized")

        if self._shutting_down:
            raise MatlabConnectionError("Engine pool is shutting down")

        timeout = timeout or self._acquire_timeout

        # Update state - engine about to be used
        update_engine(
            available_engines=self._pool.qsize(),
            status=EngineStatus.BUSY if self._pool.qsize() == 0 else EngineStatus.CONNECTED
        )

        try:
            pooled = await asyncio.wait_for(
                self._pool.get(),
                timeout=timeout
            )
        except asyncio.TimeoutError:
            raise MatlabEngineNotAvailableError(
                pool_size=self._pool_size,
                wait_timeout=timeout
            )

        # Check engine health
        if not pooled.executor.is_connected():
            logger.warning("Acquired engine is disconnected, attempting reconnect")
            try:
                await self._reconnect_engine(pooled)
            except Exception as e:
                logger.error(f"Reconnect failed: {e}")
                # Put a dead engine back - will be fixed on next acquire
                await self._pool.put(pooled)
                raise MatlabConnectionError("Engine disconnected and reconnect failed")

        pooled.last_used = datetime.now()
        pooled.use_count += 1

        try:
            yield pooled.executor
        finally:
            # Return engine to pool
            if not self._shutting_down:
                await self._pool.put(pooled)
                update_engine(available_engines=self._pool.qsize())

    async def _reconnect_engine(self, pooled: PooledEngine) -> None:
        """Attempt to reconnect a dead engine."""
        if not MATLAB_AVAILABLE:
            raise MatlabConnectionError("MATLAB Engine not available")

        logger.info("Attempting to reconnect MATLAB engine")

        # Try to quit old engine gracefully
        try:
            pooled.engine.quit()
        except Exception:
            pass

        # Start new engine
        future = matlab.engine.start_matlab(background=True)
        engine = await asyncio.to_thread(future.result)

        pooled.engine = engine
        pooled.executor = MatlabExecutor(engine)
        pooled.created_at = datetime.now()
        pooled.session_name = None

        logger.info("Successfully reconnected MATLAB engine")

    async def execute(
        self,
        code: str,
        timeout: float = 30.0,
        acquire_timeout: Optional[float] = None
    ) -> str:
        """Convenience method to execute code with automatic acquire/release.

        Args:
            code: MATLAB code to execute
            timeout: Execution timeout
            acquire_timeout: Time to wait for engine

        Returns:
            Execution output
        """
        async with self.acquire(timeout=acquire_timeout) as executor:
            return await executor.eval(code, timeout=timeout)

    async def health_check(self) -> dict:
        """Check health of all pooled engines.

        Returns:
            Dict with pool health status
        """
        results = {
            'pool_size': self._pool_size,
            'total_engines': len(self._all_engines),
            'available': self._pool.qsize(),
            'healthy': 0,
            'unhealthy': 0,
            'engines': []
        }

        for pooled in self._all_engines:
            try:
                is_healthy = pooled.executor.is_connected()
            except Exception:
                is_healthy = False

            if is_healthy:
                results['healthy'] += 1
            else:
                results['unhealthy'] += 1

            results['engines'].append({
                'session_name': pooled.session_name,
                'healthy': is_healthy,
                'use_count': pooled.use_count,
                'created_at': pooled.created_at.isoformat(),
                'last_used': pooled.last_used.isoformat()
            })

        return results

    async def shutdown(self, timeout: float = 10.0) -> None:
        """Shutdown all engines in the pool.

        Args:
            timeout: Maximum time to wait for graceful shutdown
        """
        if not self._initialized:
            return

        self._shutting_down = True
        logger.info("Shutting down MATLAB engine pool")

        update_engine(status=EngineStatus.DISCONNECTED)

        # Drain the pool
        while not self._pool.empty():
            try:
                await asyncio.wait_for(self._pool.get(), timeout=1.0)
            except asyncio.TimeoutError:
                break

        # Quit all engines
        for pooled in self._all_engines:
            try:
                pooled.engine.quit()
                logger.debug(f"Engine quit: {pooled.session_name or 'unnamed'}")
            except Exception as e:
                logger.warning(f"Error quitting engine: {e}")

        self._all_engines.clear()
        self._initialized = False
        self._shutting_down = False

        get_system_bus().emit(Events.MATLAB_DISCONNECT, {})
        logger.info("Engine pool shutdown complete")


# ============================================================================
# Global Pool Instance
# ============================================================================

_global_pool: Optional[MatlabEnginePool] = None


def get_engine_pool() -> MatlabEnginePool:
    """Get the global engine pool instance.

    Creates the pool if it doesn't exist (lazy initialization).
    Does NOT initialize the pool - call pool.initialize() explicitly.
    """
    global _global_pool
    if _global_pool is None:
        _global_pool = MatlabEnginePool()
    return _global_pool


async def initialize_pool(pool_size: int = 2, prefer_shared: bool = True) -> MatlabEnginePool:
    """Initialize the global engine pool.

    Args:
        pool_size: Number of engines to create
        prefer_shared: Whether to connect to existing shared sessions

    Returns:
        The initialized pool
    """
    global _global_pool
    if _global_pool is not None and _global_pool.is_initialized:
        logger.warning("Pool already initialized, returning existing pool")
        return _global_pool

    _global_pool = MatlabEnginePool(pool_size=pool_size, prefer_shared=prefer_shared)
    await _global_pool.initialize()
    return _global_pool


async def shutdown_pool() -> None:
    """Shutdown the global engine pool."""
    global _global_pool
    if _global_pool is not None:
        await _global_pool.shutdown()
        _global_pool = None


def reset_pool() -> None:
    """Reset the global pool (for testing)."""
    global _global_pool
    _global_pool = None
