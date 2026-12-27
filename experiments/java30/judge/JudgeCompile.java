import com.sun.source.tree.*;
import com.sun.source.util.JavacTask;
import com.sun.source.util.TreeScanner;
import java.lang.classfile.*;
import java.lang.classfile.constantpool.*;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import javax.tools.*;
import java.util.*;

/** JDK 25. Parse without annotation processors, allow only an educational Java subset,
 * compile without access to the application's classpath and inspect constant pool references.
 * The candidate class is never loaded in the compiler process.
 */
public final class JudgeCompile {
    static final Map<String,Set<String>> RULES = new HashMap<>();
    static void allow(String name, String names) {
        RULES.put(name, new HashSet<>(List.of(names.split(" "))));
    }
    static {
        allow("java/lang/Object","<init> equals toString hashCode");
        allow("java/lang/System","in out arraycopy");
        allow("java/io/PrintStream","print println printf format flush");
        allow("java/io/InputStream","read readAllBytes");
        allow("java/io/BufferedReader","<init> read readLine close");
        allow("java/io/InputStreamReader","<init> read close");
        allow("java/io/Reader","read close");
        allow("java/io/IOException","getMessage");
        allow("java/util/Scanner","<init> next nextLine nextInt nextLong nextDouble nextFloat nextByte nextShort nextBoolean hasNext hasNextLine hasNextInt hasNextLong hasNextDouble hasNextFloat useLocale useDelimiter close");
        allow("java/util/StringTokenizer","<init> countTokens hasMoreTokens nextToken");
        allow("java/util/Locale","US ROOT ENGLISH");
        allow("java/lang/String","<init> valueOf copyValueOf length isEmpty isBlank charAt substring subSequence indexOf lastIndexOf startsWith endsWith contains replace replaceAll replaceFirst split matches trim strip stripLeading stripTrailing repeat equals equalsIgnoreCase compareTo compareToIgnoreCase toLowerCase toUpperCase toCharArray join format concat toString hashCode codePointAt codePointCount");
        allow("java/lang/CharSequence","length charAt toString");
        allow("java/lang/StringBuilder","<init> length append insert setCharAt setLength replace delete deleteCharAt reverse charAt substring toString");
        allow("java/lang/StringBuffer","<init> length append reverse charAt substring toString");
        allow("java/lang/Math","abs max min sqrt cbrt pow floor ceil round sin cos tan atan atan2 log log10 exp signum toRadians toDegrees floorDiv floorMod addExact multiplyExact subtractExact");
        for (var box : List.of("Integer","Long","Short","Byte","Double","Float","Boolean","Character","Number")) {
            allow("java/lang/"+box,"parseInt parseLong parseByte parseShort parseFloat parseDouble parseBoolean valueOf intValue shortValue byteValue longValue doubleValue floatValue booleanValue charValue toString toBinaryString toHexString toOctalString compare compareTo max min sum equals digit isDigit isLetter isUpperCase isLowerCase isWhitespace isLetterOrDigit toLowerCase toUpperCase getNumericValue isFinite isNaN isInfinite");
        }
        for (var name : List.of("Exception","RuntimeException","NumberFormatException","IllegalArgumentException","ArithmeticException","IndexOutOfBoundsException","ArrayIndexOutOfBoundsException","StringIndexOutOfBoundsException","NullPointerException","Throwable")) {
            allow("java/lang/"+name,"<init> getMessage toString");
        }
        allow("java/util/Arrays","sort fill toString deepToString copyOf copyOfRange equals binarySearch asList stream");
        allow("java/util/Collections","sort reverse min max frequency");
        for (var name : List.of("Set","List","Map","HashMap","HashSet","ArrayList","LinkedList","TreeMap","TreeSet","LinkedHashSet","Deque","ArrayDeque","Queue","Stack","Collection","PriorityQueue","Iterator","Map$Entry")) {
            allow("java/util/"+name,"<init> of add addAll addFirst addLast get set iterator hasNext next remove removeFirst removeLast size contains containsKey isEmpty clear toString indexOf lastIndexOf getOrDefault put putIfAbsent keySet entrySet values getKey getValue peek push pop poll offer first last toArray");
        }
        allow("java/util/stream/IntStream","sum average min max count toArray sorted distinct");
        allow("java/util/OptionalInt","getAsInt orElse");
        allow("java/util/OptionalDouble","getAsDouble orElse");
        allow("java/lang/Iterable","iterator");
        allow("java/lang/invoke/StringConcatFactory","makeConcat makeConcatWithConstants");
        allow("java/lang/invoke/MethodHandles","-");
        allow("java/lang/invoke/MethodHandles$Lookup","-");
    }
    static final class Denied extends RuntimeException {
        Denied(String why){ super(why); }
    }
    static void require(boolean accept, String why) {
        if(!accept) throw new Denied(why);
    }
    static boolean safeClass(String type) {
        return type.equals("Main") || RULES.containsKey(type) || type.matches("\\[+[ZBCSIJFD]")
            || (type.startsWith("[") && type.endsWith(";") && type.replaceFirst("^\\[+L","").length()<type.length()
                && RULES.containsKey(type.replaceFirst("^\\[+L","").replace(";","")));
    }
    static void inspect(ClassModel model) {
        require(model.thisClass().asInternalName().equals("Main"),"class name");
        require(model.superclass().orElseThrow().asInternalName().equals("java/lang/Object") && model.interfaces().isEmpty(),"extends");
        for(var method:model.methods()) {
            require((method.flags().flagsMask() & (ClassFile.ACC_NATIVE|ClassFile.ACC_SYNCHRONIZED))==0,"native/synchronized");
        }
        for (var e:model.constantPool()) {
            if(e instanceof ClassEntry cl) {
                require(safeClass(cl.asInternalName()),"class "+cl.asInternalName());
            } else if(e instanceof MemberRefEntry ref) {
                String owner=ref.owner().asInternalName(), name=ref.name().stringValue();
                if(owner.equals("Main")) continue;
                if(owner.startsWith("[") && name.equals("clone") && safeClass(owner)) continue;
                require(RULES.getOrDefault(owner,Set.of()).contains(name),"member "+owner+"."+name);
            } else if(e instanceof MethodHandleEntry handle) {
                require(handle.reference().owner().asInternalName().equals("java/lang/invoke/StringConcatFactory"),"method handle");
            } else if(e instanceof InvokeDynamicEntry dynamic) {
                require(dynamic.bootstrap().bootstrapMethod().reference().owner().asInternalName().equals("java/lang/invoke/StringConcatFactory"),"dynamic");
            } else if(e instanceof ConstantDynamicEntry) throw new Denied("dynamic constant");
        }
    }
    static final class Check extends TreeScanner<Void,Void> {
        final Set<String> calls=new HashSet<>();
        final Set<String> types=new HashSet<>();
        int classes=0;
        Check(){
            RULES.forEach((name,methods)-> {
                if(!name.contains("invoke/")) {
                    types.add(name.replace('/','.'));
                    types.add(name.substring(name.lastIndexOf('/')+1));
                    calls.addAll(methods);
                }
            });
        }
        @Override public Void visitClass(ClassTree tree,Void v){
            require(++classes==1 && tree.getSimpleName().contentEquals("Main") && tree.getKind()==Tree.Kind.CLASS
                  && tree.getExtendsClause()==null && tree.getImplementsClause().isEmpty(),"single Main");
            for(Tree t:tree.getMembers()) if(t instanceof MethodTree m) calls.add(m.getName().toString());
            return super.visitClass(tree,v);
        }
        @Override public Void visitImport(ImportTree tree,Void v) {
            String name=tree.getQualifiedIdentifier().toString();
            require(!tree.isStatic() && (types.contains(name)|| Set.of("java.io.*","java.lang.*","java.util.*").contains(name)),"import "+name);
            return null;
        }
        @Override public Void visitNewClass(NewClassTree tree,Void v) {
            String name=tree.getIdentifier().toString().split("<")[0];
            require(types.contains(name)&&!name.endsWith("PrintStream"),"constructor "+name);
            return super.visitNewClass(tree,v);
        }
        @Override public Void visitMethodInvocation(MethodInvocationTree tree,Void v) {
            String name = tree.getMethodSelect() instanceof MemberSelectTree sel ? sel.getIdentifier().toString() : tree.getMethodSelect().toString();
            require(calls.contains(name),"call "+name);
            return super.visitMethodInvocation(tree,v);
        }
        @Override public Void visitMemberSelect(MemberSelectTree tree,Void v){
            String name=tree.getIdentifier().toString();
            require(!Set.of("class","getClass","forName","reflect","invoke","getRuntime","loader","env","exec","start").contains(name),"selector "+name);
            return super.visitMemberSelect(tree,v);
        }
        @Override public Void visitLambdaExpression(LambdaExpressionTree t,Void v){throw new Denied("lambda");}
        @Override public Void visitAnnotation(AnnotationTree t,Void v){throw new Denied("annotation");}
        @Override public Void visitMemberReference(MemberReferenceTree t,Void v){throw new Denied("method reference");}
    }
    static int check() throws Exception {
        JavaCompiler compiler=ToolProvider.getSystemJavaCompiler();
        DiagnosticCollector<JavaFileObject> diagnostics=new DiagnosticCollector<>();
        try(var files=compiler.getStandardFileManager(diagnostics,Locale.ROOT,StandardCharsets.UTF_8)){
            var options=List.of("-proc:none","--release","25","--limit-modules","java.base","-classpath",".","-sourcepath",".","-d",".","-g:none","-implicit:none");
            var task=(JavacTask)compiler.getTask(null,files,diagnostics,options,null,files.getJavaFileObjects("Main.java"));
            var units=task.parse();
            var check=new Check();
            for(var tree:units){
                require(tree.getPackageName()==null && tree.getModule()==null,"package/module");
                check.scan(tree,null);
            }
            if(!errors(diagnostics)) {
                task.analyze();
                if(!errors(diagnostics))task.generate();
            }
            if(errors(diagnostics)){
                var d=diagnostics.getDiagnostics().stream().filter(it->it.getKind()==Diagnostic.Kind.ERROR).findFirst().orElseThrow();
                System.out.println("line "+d.getLineNumber()+" "+d.getCode());
                return 1;
            }
            try(var listing=Files.list(Path.of("."))){
                require(listing.filter(p->p.toString().endsWith(".class")).count()==1 && Files.isRegularFile(Path.of("Main.class")),"class count");
            }
            var model=ClassFile.of().parse(Path.of("Main.class"));
            inspect(model);
            return 0;
        }
    }
    static boolean errors(DiagnosticCollector<JavaFileObject> d) {
        return d.getDiagnostics().stream().anyMatch(x->x.getKind()==Diagnostic.Kind.ERROR);
    }
    public static void main(String[] args)throws Exception {
        try { System.exit(check()); }
        catch(Denied e){ System.out.println(e.getMessage());System.exit(3); }
    }
}
