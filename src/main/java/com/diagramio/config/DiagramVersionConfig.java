package com.diagramio.config;

import com.diagramio.domain.IdGenerator;
import com.diagramio.domain.TransactionRunner;
import com.diagramio.domain.diagram.DiagramRepository;
import com.diagramio.domain.version.DiagramVersionRepository;
import com.diagramio.domain.version.DiagramVersionService;
import com.diagramio.infrastructure.DataFeatureProperties;
import java.time.Clock;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
@EnableConfigurationProperties(DataFeatureProperties.class)
public class DiagramVersionConfig {

    @Bean
    public DiagramVersionService diagramVersionService(DiagramRepository diagramRepository,
                                                       DiagramVersionRepository versionRepository,
                                                       TransactionRunner transactionRunner,
                                                       Clock clock,
                                                       IdGenerator ids) {
        return new DiagramVersionService(diagramRepository, versionRepository, transactionRunner, clock,
                ids);
    }
}
