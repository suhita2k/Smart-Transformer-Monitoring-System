const DEFAULT_ROUTE = "dashboard";

function updateActiveNavigation() {
  const route = window.location.hash.slice(1) || DEFAULT_ROUTE;
  const links = document.querySelectorAll(".navigation .nav-link");

  links.forEach((link) => {
    const isActive = link.hash.slice(1) === route;
    link.classList.toggle("is-active", isActive);

    if (isActive) {
      link.setAttribute("aria-current", "page");
    } else {
      link.removeAttribute("aria-current");
    }
  });
}

export function initializeRouter() {
  window.addEventListener("hashchange", updateActiveNavigation);
  updateActiveNavigation();
}
