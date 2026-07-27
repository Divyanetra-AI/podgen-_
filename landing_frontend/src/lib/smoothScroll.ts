import Lenis from 'lenis';
import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';

gsap.registerPlugin(ScrollTrigger);

let lenis: Lenis | null = null;
let tickerAttached = false;

function createLenis(): Lenis {
  const instance = new Lenis({
    // lerp (per-frame damping), not duration (fixed-length eased tween) —
    // duration mode restarts its ease curve on every wheel/trackpad delta,
    // so continuous input never lets the tween finish and scroll reads as
    // stuck/laggy. lerp tracks the live input target every frame instead.
    lerp: 0.1,
    smoothWheel: true,
  });
  instance.on('scroll', ScrollTrigger.update);

  // Attach the driver exactly once. It reads the module-level `lenis`, so it
  // keeps working across destroy/recreate cycles and no-ops while null —
  // re-adding it per instance would stack duplicate raf calls.
  if (!tickerAttached) {
    gsap.ticker.add((time) => {
      lenis?.raf(time * 1000);
    });
    gsap.ticker.lagSmoothing(0);
    tickerAttached = true;
  }
  return instance;
}

export function initSmoothScroll(): void {
  // #root (this bundle) stays mounted in the DOM even while a different
  // "screen" in static/index.html (login/setup/onboarding/pending/dashboard)
  // is the visible one, so Lenis must fully release wheel/touch input
  // whenever #landingScreen isn't the active screen.
  //
  // This DESTROYS and recreates the instance rather than calling
  // stop()/start(). Lenis's stop() is a scroll *lock* (its use case is
  // modals): it sets isStopped, and onVirtualScroll then calls
  // preventDefault() on every wheel and touch event —
  //
  //     if (this.isStopped || this.isLocked) {
  //       if (event.cancelable) event.preventDefault()
  //       return
  //     }
  //
  // — which froze scrolling outright on every other screen instead of
  // handing it back. The onboarding form is taller than a laptop viewport,
  // so it was completely unusable: the submit button could not be reached.
  // Only destroy() removes the virtual-scroll listeners and restores native
  // scrolling. Note this class of bug is invisible to programmatic
  // window.scrollTo() checks, which never go through the wheel handler.
  const landingScreen = document.getElementById('landingScreen');
  if (!landingScreen) {
    lenis = lenis ?? createLenis();
    return;
  }

  const sync = () => {
    const isLanding = landingScreen.classList.contains('active');
    if (isLanding && !lenis) {
      lenis = createLenis();
    } else if (!isLanding && lenis) {
      lenis.destroy();
      lenis = null;
    }
  };
  sync();
  new MutationObserver(sync).observe(landingScreen, { attributes: true, attributeFilter: ['class'] });
}

export function smoothScrollTo(target: string | HTMLElement, offset = -90): void {
  if (lenis) {
    lenis.scrollTo(target, { offset, duration: 1.2 });
    return;
  }
  const el = typeof target === 'string' ? document.querySelector(target) : target;
  el?.scrollIntoView({ behavior: 'smooth' });
}
