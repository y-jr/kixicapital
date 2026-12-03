import 'dart:async';
import 'dart:convert';
import 'dart:math';
import 'dart:typed_data';

import 'package:dio/dio.dart';

import '../auth/contrato_sessao_web.dart';
import '../auth/sessao.dart';
import '../auth/trinco_entre_separadores.dart';
import '../config.dart';
import 'problema_api.dart';

/// Cliente HTTP da API. Acrescenta o token, a chave de idempotência nas escritas
/// financeiras (RNF-11), renova a sessão quando o token de acesso expira (RNF-08) e
/// converte erros em [ProblemaApi].
class ClienteApi {
  ClienteApi({
    required KixiConfig config,
    required this.sessao,
    Dio? dio,
    this.aoTerminarSessao,
  }) : _dio = dio ?? Dio(BaseOptions(baseUrl: config.baseApiV1)),
       _origemApi = Uri.parse(config.baseApiV1).origin,
       refreshEmCookie = config.refreshEmCookie {
    _dio.options
      ..connectTimeout = const Duration(seconds: 15)
      ..receiveTimeout = const Duration(seconds: 30);
    _dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (opcoes, handler) async {
          // Web: a autenticação vai com o cookie HttpOnly do refresh (ContratoSessaoWeb).
          // Só nestes pedidos: os outros não precisam do cookie e um URL de outro host
          // (ex.: um ficheiro pré-assinado do MinIO) recusaria credenciais no CORS.
          if (refreshEmCookie && _eAutenticacao(opcoes.path)) {
            opcoes.headers[ContratoSessaoWeb.cabecalhoCliente] =
                ContratoSessaoWeb.clienteWeb;
            opcoes.extra[ContratoSessaoWeb.extraComCredenciais] = true;
          }
          // O token só vai para a API: nunca para um URL absoluto de outro host (ex.: um
          // ficheiro pré-assinado do MinIO).
          if (!_eAutenticacao(opcoes.path) && opcoes.uri.origin == _origemApi) {
            final token = await sessao.tokenAcesso();
            if (token != null) {
              opcoes.headers['Authorization'] = 'Bearer $token';
            }
          }
          handler.next(opcoes);
        },
        onError: (erro, handler) async {
          final resposta = erro.response;
          final opcoes = erro.requestOptions;
          if (resposta?.statusCode == 401 &&
              !_eAutenticacao(opcoes.path) &&
              opcoes.extra['kixi.repetido'] != true) {
            final novo = await _renovarUmaVez(
              opcoes.headers['Authorization'] as String?,
            );
            if (novo != null) {
              opcoes
                ..headers['Authorization'] = 'Bearer $novo'
                ..extra['kixi.repetido'] = true;
              try {
                handler.resolve(await _dio.fetch<dynamic>(opcoes));
              } on DioException catch (e) {
                handler.next(e);
              }
              return;
            }
          }
          if (resposta != null) {
            handler.reject(
              DioException(
                requestOptions: opcoes,
                response: resposta,
                error: ProblemaApi.deJson(
                  resposta.statusCode ?? 0,
                  _corpoDoErro(resposta.data),
                  retryAfter: resposta.headers.value('retry-after'),
                ),
              ),
            );
            return;
          }
          handler.next(erro);
        },
      ),
    );
  }

  final Dio _dio;
  final String _origemApi;
  final ArmazenamentoSessao sessao;

  /// Web: o refresh token está num cookie HttpOnly e nunca passa pela app.
  final bool refreshEmCookie;

  /// Chamado quando a sessão deixa de ser renovável (refresh expirado ou revogado).
  void Function()? aoTerminarSessao;

  static final _aleatorio = Random.secure();

  /// Nome do trinco da Web Locks API que serializa os refresh entre separadores.
  static const _trincoRefresh = 'kixi.auth.refresh';
  Future<String?>? _renovacaoEmCurso;

  /// Os pedidos de autenticação não levam token nem tentam renovar a sessão.
  static bool _eAutenticacao(String caminho) =>
      caminho.startsWith(ContratoSessaoWeb.prefixoAuth);

  Future<T> obter<T>(String caminho, {Map<String, dynamic>? query}) =>
      _executar(() => _dio.get<T>(caminho, queryParameters: query));

  /// Um ficheiro (ex.: CSV de um relatório) em bytes, como vem da API.
  Future<Uint8List> obterBytes(
    String caminho, {
    Map<String, dynamic>? query,
  }) async => Uint8List.fromList(
    await _executar(
      () => _dio.get<List<int>>(
        caminho,
        queryParameters: query,
        options: Options(responseType: ResponseType.bytes),
      ),
    ),
  );

  /// Nos pedidos de bytes, o erro (problem+json) também chega em bytes.
  static Object? _corpoDoErro(Object? dados) {
    if (dados is! List<int>) return dados;
    try {
      return jsonDecode(utf8.decode(dados));
    } on FormatException {
      return null;
    }
  }

  /// Nas escritas financeiras vai sempre uma `Idempotency-Key` (RNF-11). Quem repete o
  /// mesmo pedido (ex.: falha de rede) passa a mesma [chaveIdempotencia], para não duplicar.
  Future<T> enviar<T>(
    String caminho, {
    Object? corpo,
    bool financeiro = false,
    String? chaveIdempotencia,
  }) => _executar(
    () => _dio.post<T>(
      caminho,
      data: corpo,
      options: Options(
        headers: {
          if (financeiro || chaveIdempotencia != null)
            'Idempotency-Key': chaveIdempotencia ?? novaChaveIdempotencia(),
        },
      ),
    ),
  );

  /// PUT (ex.: preferências de notificação). Não é uma escrita financeira.
  Future<T> substituir<T>(String caminho, {Object? corpo}) =>
      _executar(() => _dio.put<T>(caminho, data: corpo));

  Future<T> apagar<T>(String caminho) =>
      _executar(() => _dio.delete<T>(caminho));

  /// 128 bits aleatórios em hexadecimal. Guardar e reutilizar a mesma chave se o pedido
  /// for repetido pelo utilizador (ex.: falha de rede), para não duplicar a operação.
  static String novaChaveIdempotencia() => List.generate(
    16,
    (_) => _aleatorio.nextInt(256).toRadixString(16).padLeft(2, '0'),
  ).join();

  /// Uma só renovação de cada vez: o backend trata dois refresh em paralelo com o mesmo
  /// token como reutilização e termina a sessão. Os pedidos que falham em simultâneo
  /// esperam pela mesma renovação.
  Future<String?> _renovarUmaVez(String? autorizacaoUsada) async {
    // Se o token guardado já não é o que falhou, outra renovação já o trocou: repete-se o
    // pedido com o novo, sem gastar o refresh outra vez.
    final atual = await sessao.tokenAcesso();
    if (atual != null && autorizacaoUsada != 'Bearer $atual') return atual;
    return _renovacaoEmCurso ??= _renovar().whenComplete(
      () => _renovacaoEmCurso = null,
    );
  }

  /// Web, ao abrir ou recarregar a página: o token de acesso só existia em memória, por
  /// isso pede-se um novo com o cookie do refresh. Devolve null se não houver sessão (sem
  /// cookie, expirado ou revogado) ou sem rede; não avisa [aoTerminarSessao], porque
  /// ainda não havia sessão aberta.
  Future<String?> recuperarSessao() async {
    final atual = await sessao.tokenAcesso();
    if (atual != null) return atual;
    return _renovacaoEmCurso ??= _renovar(avisar: false)
        .whenComplete(() => _renovacaoEmCurso = null);
  }

  Future<String?> _renovar({bool avisar = true}) async {
    final refresh = refreshEmCookie ? null : await sessao.tokenRefresh();
    if (!refreshEmCookie && refresh == null) return null;
    try {
      Future<Response<Map<String, dynamic>>> pedir() =>
          _dio.post<Map<String, dynamic>>(
            '/auth/refresh',
            // Na web, corpo vazio: o refresh vai no cookie.
            data: refreshEmCookie ? null : {'refresh_token': refresh},
          );
      // Na web, um refresh de cada vez entre separadores (o cookie é partilhado).
      final resposta = refreshEmCookie
          ? await comTrincoEntreSeparadores(_trincoRefresh, pedir)
          : await pedir();
      final dados = resposta.data!;
      final acesso = dados['access_token'] as String;
      await sessao.guardar(
        acesso: acesso,
        refresh: refreshEmCookie ? null : dados['refresh_token'] as String,
      );
      return acesso;
    } on DioException catch (e) {
      // Só um refresh recusado termina a sessão. Sem rede, 429 ou 5xx (ex.: durante um
      // deploy na VPS) a sessão mantém-se e a próxima tentativa renova.
      if (const {400, 401, 403}.contains(e.response?.statusCode)) {
        await sessao.terminar();
        if (avisar) aoTerminarSessao?.call();
      }
      return null;
    }
  }

  Future<T> _executar<T>(Future<Response<T>> Function() pedido) async {
    try {
      final resposta = await pedido();
      return resposta.data as T;
    } on DioException catch (e) {
      final erro = e.error;
      if (erro is ProblemaApi) throw erro;
      if (e.response == null) throw ProblemaApi.semLigacao;
      rethrow;
    }
  }
}
