/* Huf page script: mirror the Frappe desk theme (or the OS scheme) onto <html data-theme>. */

export function setup() {
	const root = document.documentElement
	const pref = window.frappe?.boot?.desk_theme
	const media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null
	const apply = () => root.setAttribute("data-theme", media && media.matches ? "dark" : "light")
	if (pref === "Dark" || pref === "Light") {
		root.setAttribute("data-theme", pref.toLowerCase())
		return {}
	}
	apply()
	if (media?.addEventListener) {
		if (window.__hufThemeSync) media.removeEventListener("change", window.__hufThemeSync)
		window.__hufThemeSync = apply
		media.addEventListener("change", apply)
	}
	return {}
}

export default setup
