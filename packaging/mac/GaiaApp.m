// GaiaApp.m — casca nativa do macOS para o web do `gaia serve`.
//
// Nao reimplementa a UI: abre um WKWebView apontando para o servidor local
// (127.0.0.1:8787) e, se o motor nao estiver de pe, sobe `gaia serve
// --no-telegram` como processo filho. Ao fechar, derruba o filho com SIGTERM.
//
// Com `GAIA_SERVE_URL` definido no ambiente, o app nao sobe motor nenhum:
// conecta direto (ex.: instancia do mini em http://gaia:8787).
//
// Objective-C de proposito: o toolchain Swift destes CommandLineTools esta com
// o `module.modulemap` duplicado (erro `redefinition of module
// 'SwiftBridging'`); o ObjC compila limpo com `clang -framework Cocoa
// -framework WebKit`, sem Xcode nem dependencias.

#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>

// MARK: - helpers de caminho

static BOOL executa(NSString *caminho) {
    return [[NSFileManager defaultManager] isExecutableFileAtPath:caminho];
}

/// Pai de `url`, ou nil na raiz.
///
/// `URLByDeletingLastPathComponent` na raiz devolve `/..`, que nao e igual a
/// `/`: comparar `.path` cru dava loop infinito (`/` -> `/..` -> `/../..` ...)
/// e travava a main thread no bundle fora de um repo. Normalizar antes de
/// comparar fecha o caso.
static NSURL *paiDe(NSURL *url) {
    if (url == nil) return nil;
    NSString *base = url.path;
    if (base.length == 0 || [base isEqualToString:@"/"]) return nil;
    NSURL *pai = [url URLByDeletingLastPathComponent];
    if (pai.path.length == 0) return nil;
    if ([[pai.path stringByStandardizingPath]
            isEqualToString:[base stringByStandardizingPath]]) return nil;
    return pai;
}

/// Procura o motor, nesta ordem:
///
/// 1. `GAIA_BINARY` (apontar para qualquer lugar);
/// 2. o runtime embutido no bundle (`Contents/Resources/runtime/gaia`, o
///    build `--self-contained`): Python e site-packages vivem ao lado, entao
///    o app roda de `/Applications`, de um DMG montado ou movido;
/// 3. `.venv/bin/gaia` subindo a partir do bundle (o app vive em
///    `<repo>/build/Gaia.app`, entao subir acha o venv do repo);
/// 4. o PATH e, por fim, ~/.local/bin/gaia.
static NSString *resolverGaia(void) {
    NSFileManager *fm = [NSFileManager defaultManager];
    NSDictionary *env = [[NSProcessInfo processInfo] environment];

    NSString *bin = env[@"GAIA_BINARY"];
    if (bin.length && executa(bin)) return bin;

    NSString *embutido = [[[NSBundle mainBundle] resourcePath]
        stringByAppendingPathComponent:@"runtime/gaia"];
    if (executa(embutido)) return embutido;

    NSString *exe = [[NSBundle mainBundle] executablePath];
    NSURL *atual = [[[NSURL fileURLWithPath:exe] URLByDeletingLastPathComponent]
        URLByStandardizingPath];
    while (atual != nil) {
        NSString *candidato = [[atual URLByAppendingPathComponent:@".venv/bin/gaia"] path];
        if (executa(candidato)) return candidato;
        atual = paiDe(atual);
    }

    NSString *path = env[@"PATH"] ?: @"/usr/bin:/bin:/usr/sbin:/sbin";
    for (NSString *parte in [path componentsSeparatedByString:@":"]) {
        NSString *candidato = [[NSURL fileURLWithPath:parte]
            URLByAppendingPathComponent:@"gaia"].path;
        if (executa(candidato)) return candidato;
    }

    NSString *home = env[@"HOME"] ?: NSHomeDirectory();
    NSString *local = [[NSURL fileURLWithPath:home]
        URLByAppendingPathComponent:@".local/bin/gaia"].path;
    if (executa(local)) return local;

    (void)fm;
    return nil;
}

/// URL base do motor: `GAIA_SERVE_URL` (conexao) ou o loopback padrao.
static NSURL *urlDoServidor(void) {
    NSDictionary *env = [[NSProcessInfo processInfo] environment];
    NSString *raw = env[@"GAIA_SERVE_URL"];
    if (raw.length) {
        NSURL *url = [NSURL URLWithString:raw];
        if (url) return url;
    }
    NSString *porta = env[@"GAIA_SERVE_PORT"] ?: @"8787";
    return [NSURL URLWithString:[NSString stringWithFormat:@"http://127.0.0.1:%@", porta]];
}

/// Sobe a arvore a partir do bundle ate achar a raiz do repo (tem gaia/__init__.py).
/// O bundle self-contained nao tem repo em volta: devolve nil e o motor roda
/// com o `cwd` que o LaunchServices deu (`/`), que e o esperado -- os dados
/// ficam em `~/.local/share/gaia` de qualquer jeito.
static NSString *caminhoDoRepo(void) {
    NSFileManager *fm = [NSFileManager defaultManager];
    NSString *exe = [[NSBundle mainBundle] executablePath];
    NSURL *atual = [[[NSURL fileURLWithPath:exe] URLByDeletingLastPathComponent]
        URLByStandardizingPath];
    while (atual != nil) {
        NSString *initPy = [[atual URLByAppendingPathComponent:@"gaia/__init__.py"] path];
        if ([fm fileExistsAtPath:initPy]) return atual.path;
        atual = paiDe(atual);
    }
    return nil;
}

// MARK: - controlador da janela

@interface AppDelegate : NSObject <NSApplicationDelegate>
@property (strong) NSTask *filho;
@property (strong) WKWebView *webView;
@property (strong) NSWindow *janela;
@property (copy) NSURL *url;

- (void)iniciarMotor;
- (void)subirMotor:(NSURL *)url;
- (void)sondarServidor:(NSURL *)url
             tentativa:(NSInteger)tentativa
                maximo:(NSInteger)maximo
                 aoFim:(void (^)(BOOL))aoFim;
- (void)recarregar:(id)sender;
- (void)abrirNoNavegador:(id)sender;
- (void)abrirPainel:(id)sender;
@end

@implementation AppDelegate

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
    [self montarMenu];

    WKWebViewConfiguration *config = [[WKWebViewConfiguration alloc] init];
    WKWebView *webView = [[WKWebView alloc] initWithFrame:NSMakeRect(0, 0, 100, 100)
                                            configuration:config];
    self.webView = webView;

    NSWindow *janela = [[NSWindow alloc]
        initWithContentRect:NSMakeRect(0, 0, 1180, 780)
                  styleMask:(NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
                             NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable)
                    backing:NSBackingStoreBuffered
                      defer:NO];
    janela.title = @"Gaia";
    janela.contentMinSize = NSMakeSize(760, 520);
    [janela center];
    janela.contentView = webView;
    [janela setFrameAutosaveName:@"GaiaJanela"];
    [janela makeKeyAndOrderFront:nil];
    self.janela = janela;

    [NSApp activateIgnoringOtherApps:YES];
    [self iniciarMotor];
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender {
    return YES;
}

- (void)applicationWillTerminate:(NSNotification *)notification {
    if (self.filho && self.filho.isRunning) {
        [self.filho terminate]; // SIGTERM: o `gaia serve` faz parada graciosa.
    }
}

- (BOOL)applicationSupportsSecureRestorableState:(NSApplication *)app { return YES; }

// MARK: - motor

- (void)iniciarMotor {
    NSURL *url = urlDoServidor();
    self.url = url;

    if ([[[NSProcessInfo processInfo] environment][@"GAIA_SERVE_URL"] length] > 0) {
        [self.webView loadRequest:[NSURLRequest requestWithURL:url]];
        return;
    }

    __weak typeof(self) fraca = self;
    // Sonda curta: motor ja no ar? (ex.: `gaia serve` aberto no terminal, ou
    // acabou de subir). 5s cobrem o boot frio sem abrir dois processos no mesmo
    // banco ("um unico processo escritor" e invariante do repo).
    [self sondarServidor:url tentativa:0 maximo:20 aoFim:^(BOOL pronto) {
        if (pronto) {
            [fraca.webView loadRequest:[NSURLRequest requestWithURL:url]];
            return;
        }
        [fraca subirMotor:url];
    }];
}

- (void)subirMotor:(NSURL *)url {
    NSString *binario = resolverGaia();
    if (binario == nil) {
        [self apresentarErro:
            @"Nao encontrei o binario do gaia.\n\n"
             "Clone o repo e rode `uv sync` nele (o app procura `.venv/bin/gaia`), "
             "ou aponte `GAIA_BINARY` para o executavel."];
        return;
    }

    NSTask *tarefa = [[NSTask alloc] init];
    tarefa.executableURL = [NSURL fileURLWithPath:binario];
    tarefa.arguments = @[ @"serve", @"--no-telegram" ];
    NSString *repo = caminhoDoRepo();
    // Sem repo em volta (bundle self-contained) o cwd vira o HOME: o agente e
    // a ferramenta de shell trabalham num lugar previsivel em vez da raiz do
    // disco que o LaunchServices entrega.
    tarefa.currentDirectoryURL = repo
        ? [NSURL fileURLWithPath:repo]
        : [NSURL fileURLWithPath:NSHomeDirectory()];
    NSError *erro = nil;
    if (![tarefa launchAndReturnError:&erro]) {
        [self apresentarErro:
            [NSString stringWithFormat:@"Nao consegui subir o motor: %@", erro.localizedDescription]];
        return;
    }
    self.filho = tarefa;

    __weak typeof(self) fraca = self;
    // 250 ms por tentativa. 240 = 60 s: o boot frio de um bundle
    // self-contained numa maquina limpa (import + `config --init` + SQLite)
    // levou 11 s no Mac Intel mais lento que testamos; 15 s era apertado
    // demais e virava alerta de erro numa primeira abertura legitima.
    [self sondarServidor:url tentativa:0 maximo:240 aoFim:^(BOOL pronto) {
        if (pronto) {
            [fraca.webView loadRequest:[NSURLRequest requestWithURL:url]];
        } else {
            if (fraca.filho.isRunning) [fraca.filho terminate];
            [fraca apresentarErro:
                @"O motor nao respondeu em 60s.\n\n"
                 "Rode `gaia serve` no terminal para ver o erro."];
        }
    }];
}

- (void)sondarServidor:(NSURL *)url
             tentativa:(NSInteger)tentativa
                maximo:(NSInteger)maximo
                 aoFim:(void (^)(BOOL))aoFim {
    if (tentativa >= maximo) {
        dispatch_async(dispatch_get_main_queue(), ^{ aoFim(NO); });
        return;
    }
    NSURL *saude = [url URLByAppendingPathComponent:@"health"];
    NSURLRequest *req = [NSURLRequest requestWithURL:saude
                                         cachePolicy:NSURLRequestReloadIgnoringLocalCacheData
                                     timeoutInterval:1];
    __weak typeof(self) fraca = self;
    [[[NSURLSession sharedSession] dataTaskWithRequest:req
        completionHandler:^(NSData *dados, NSURLResponse *resp, NSError *erro) {
        BOOL ok = NO;
        if (erro == nil && [resp isKindOfClass:[NSHTTPURLResponse class]]) {
            NSHTTPURLResponse *http = (NSHTTPURLResponse *)resp;
            if (http.statusCode == 200 && dados != nil) {
                NSDictionary *json = [NSJSONSerialization JSONObjectWithData:dados options:0 error:nil];
                if ([json[@"ok"] isKindOfClass:[NSNumber class]] && [json[@"ok"] boolValue]) ok = YES;
            }
        }
        if (ok) {
            dispatch_async(dispatch_get_main_queue(), ^{ aoFim(YES); });
            return;
        }
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 250 * NSEC_PER_MSEC),
                       dispatch_get_main_queue(), ^{
            [fraca sondarServidor:url tentativa:tentativa + 1 maximo:maximo aoFim:aoFim];
        });
    }] resume];
}

// MARK: - ui

- (void)recarregar:(id)sender { [self.webView reload]; }

- (void)abrirNoNavegador:(id)sender {
    [[NSWorkspace sharedWorkspace] openURL:self.url];
}

- (void)abrirPainel:(id)sender {
    [[NSWorkspace sharedWorkspace] openURL:[self.url URLByAppendingPathComponent:@"control"]];
}

- (void)apresentarErro:(NSString *)mensagem {
    NSAlert *alerta = [[NSAlert alloc] init];
    alerta.alertStyle = NSAlertStyleCritical;
    alerta.messageText = @"Gaia";
    alerta.informativeText = mensagem;
    [alerta addButtonWithTitle:@"OK"];
    [alerta runModal];
}

- (void)montarMenu {
    NSMenu *principal = [[NSMenu alloc] init];

    NSMenuItem *itemApp = [[NSMenuItem alloc] init];
    [principal addItem:itemApp];
    NSMenu *menuApp = [[NSMenu alloc] init];
    itemApp.submenu = menuApp;
    [menuApp addItemWithTitle:@"Sobre Gaia"
                       action:@selector(orderFrontStandardAboutPanel:)
                keyEquivalent:@""];
    [menuApp addItem:[NSMenuItem separatorItem]];
    [menuApp addItemWithTitle:@"Fechar Janela"
                       action:@selector(performClose:)
                keyEquivalent:@"w"];
    [menuApp addItemWithTitle:@"Encerrar Gaia"
                       action:@selector(terminate:)
                keyEquivalent:@"q"];

    NSMenuItem *itemVer = [[NSMenuItem alloc] init];
    [principal addItem:itemVer];
    NSMenu *menuVer = [[NSMenu alloc] initWithTitle:@"Ver"];
    itemVer.submenu = menuVer;
    [menuVer addItemWithTitle:@"Atualizar"
                       action:@selector(recarregar:)
                keyEquivalent:@"r"];
    [menuVer addItem:[NSMenuItem separatorItem]];
    [menuVer addItemWithTitle:@"Abrir no navegador"
                       action:@selector(abrirNoNavegador:)
                keyEquivalent:@""];
    [menuVer addItemWithTitle:@"Abrir Control Center"
                       action:@selector(abrirPainel:)
                keyEquivalent:@""];

    NSApp.mainMenu = principal;
}

@end

// MARK: - ponto de entrada

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        AppDelegate *delegado = [[AppDelegate alloc] init];
        app.delegate = delegado;
        [app run];
    }
    return 0;
}
