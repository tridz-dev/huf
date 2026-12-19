from playwright.sync_api import sync_playwright
B="https://pbk.node-sw.tridz.in"
L="document.querySelector('.huf-deskai-launcher')"
with sync_playwright() as p:
    b=p.chromium.launch(executable_path="/usr/bin/google-chrome")
    for theme in ("light","dark"):
        for name,(w,h),route in (("desk",(1400,900),"/desk/student-management"),("phone",(390,800),"/desk/student-management"),("list",(1400,900),"/desk/user")):
            pg=b.new_page(viewport={"width":w,"height":h},device_scale_factor=2)
            pg.goto(B+"/login"); pg.request.post(B+"/api/method/login",form={"usr":"Administrator","pwd":"admin"})
            pg.goto(B+route); pg.wait_for_timeout(4500)
            pg.evaluate(f"document.documentElement.setAttribute('data-theme','{theme}')"); pg.wait_for_timeout(400)
            clip={"x":w-400,"y":h-160,"width":400,"height":160}
            pre=f"v2/{name}-{theme}"
            pg.screenshot(path=f"{pre}-idle.png",clip=clip)
            if name!="phone":
                pg.hover(".huf-deskai-launcher"); pg.wait_for_timeout(700)
                pg.screenshot(path=f"{pre}-hover.png",clip=clip); pg.mouse.move(5,5); pg.wait_for_timeout(300)
            pg.evaluate(f"window.hufDeskaiLauncher.setBusy({L},true)"); pg.wait_for_timeout(300)
            pg.screenshot(path=f"{pre}-running.png",clip=clip)
            if name=="desk":
                pg.hover(".huf-deskai-launcher"); pg.wait_for_timeout(700); pg.screenshot(path=f"{pre}-running-tip.png",clip=clip); pg.mouse.move(5,5)
            pg.evaluate(f"window.hufDeskaiLauncher.setBusy({L},false);window.hufDeskaiLauncher.badge({L},3)"); pg.wait_for_timeout(500)
            pg.screenshot(path=f"{pre}-badge.png",clip=clip)
            print(name,theme,pg.evaluate(f"{L}.getAttribute('aria-label')"), pg.evaluate(f"getComputedStyle({L}).width"))
            pg.close()
