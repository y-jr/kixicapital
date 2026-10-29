import 'dart:math';

import 'package:dio/dio.dart';

import '../auth/sessao.dart';
import '../config.dart';
import 'problema_api.dart';

/// Cliente HTTP da API. Acrescenta o token, a chave de idempotência nas escritas
/// financeiras (RNF-11) e converte erros em [ProblemaApi].
class ClienteApi {
  ClienteApi({required KixiConfig config, required this.sessao, Dio? dio})
    : _dio = dio ?? Dio(BaseOptions(baseUrl: config.baseApiV1)) {
    _dio.options
      ..connectTimeout = const Duration(seconds: 15)
      ..receiveTimeout = const Duration(seconds: 30);
    _dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (opcoes, handler) async {
          final token = await sessao.tokenAcesso();
          if (token != null) opcoes.headers['Authorization'] = 'Bearer $token';
          handler.next(opcoes);
        },
        onError: (erro, handler) {
          final resposta = erro.response;
          if (resposta != null) {
            handler.reject(
              DioException(
                requestOptions: erro.requestOptions,
                response: resposta,
                error: ProblemaApi.deJson(
                  resposta.statusCode ?? 0,
                  resposta.data,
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
  final ArmazenamentoSessao sessao;
  static final _aleatorio = Random.secure();

  Future<T> obter<T>(String caminho, {Map<String, dynamic>? query}) =>
      _executar(() => _dio.get<T>(caminho, queryParameters: query));

  Future<T> enviar<T>(
    String caminho, {
    Object? corpo,
    bool financeiro = false,
  }) => _executar(
    () => _dio.post<T>(
      caminho,
      data: corpo,
      options: Options(
        headers: {if (financeiro) 'Idempotency-Key': novaChaveIdempotencia()},
      ),
    ),
  );

  Future<T> apagar<T>(String caminho) =>
      _executar(() => _dio.delete<T>(caminho));

  /// 128 bits aleatórios em hexadecimal. Guardar e reutilizar a mesma chave se o pedido
  /// for repetido pelo utilizador (ex.: falha de rede), para não duplicar a operação.
  static String novaChaveIdempotencia() => List.generate(
    16,
    (_) => _aleatorio.nextInt(256).toRadixString(16).padLeft(2, '0'),
  ).join();

  Future<T> _executar<T>(Future<Response<T>> Function() pedido) async {
    try {
      final resposta = await pedido();
      return resposta.data as T;
    } on DioException catch (e) {
      final erro = e.error;
      if (erro is ProblemaApi) throw erro;
      rethrow;
    }
  }
}
